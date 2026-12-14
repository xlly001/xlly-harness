# -*- coding: utf-8 -*-
"""TUI 显示缺陷回归：R2 footer 会话名门槛 / R3 提问面板撞名 / B-02 弹窗按压记账 / B-04 哨兵接线。

来源（2026-11-08 两轮审计）：
  · R2 `cli/tui_footer_view.py:footer_geometry`：会话名被 `int(cols) >= 96`
    **硬门槛**挡住 —— 95 列时 footer 只有 13 列内容、剩 82 列全空也不显示
    （96 列才出现）。现在只留「剩余空间 `_room > 6`」判据。
  · R3 `cli/tui_panelview.py:ask_panel` / `cli/tui_composer.py:_ask_labels`
    **各写一份** `append("跳过")`：内置「丢弃整题」按钮与服务端选项撞名，
    面板出现两个同名按钮（一个提交空答案、一个提交「跳过」），点错就丢整题。
    现在标签唯一来源 `ask_panelview.ask_labels()`，内置按钮走 i18n
    `ask.dismiss`（zh 跳过此问 / en Skip question），撞名自动加序号。
  · B-04 `cli/tui_keys.py` Enter 路径的裸「跳过」哨兵改走统一取值函数
    `_ask_value()`（内置末位按钮 → 空答案，其余原样）。
  · B-02 `cli/tui_keys.py:_key_overlays` popup 分支点击后没有登记
    `_press_click`，SGR 终端配对的 `mouse_release` 会再分发一次 `_click`，
    落到弹窗底下那一层（底层对话/按钮）二次动作。

本文件独立可跑（不依赖其它 tui_* 测试的 module 级状态）：
    python tests/tui_display_bugfix_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402,F401

# 数据根隔离 + 去掉环境噪声（NO_COLOR 会改色档，本测试断言的是布局/文案）。
# 注意：这里必须**强制赋值**，不能用 `setdefault` —— tests/ 里用 setdefault 决定
# 落盘位置会把产物写进共享根（见 scripts/root_env_audit.py 的静态守卫）。
os.environ["XLLY_DATA"] = tmpdir("display-bugfix")
os.environ.pop("NO_COLOR", None)
os.environ.setdefault("XLLY_CLI_COLOR", "truecolor")

from xlly_harness import i18n                      # noqa: E402
from xlly_harness.cli import tui_app as V          # noqa: E402
from xlly_harness.cli import tui_panelview as PV   # noqa: E402
from xlly_harness.cli.widths import dw             # noqa: E402
from xlly_harness.cli.ui_spec import plain         # noqa: E402
from tui_app_test import _app                      # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _frame_text(st, cols, rows):
    return "\n".join(plain(x) for x in V.render_frame(st, cols, rows))


def _ask_state(options, sel=0):
    st = V.State()
    st.msgs = [V.Msg("assistant", "需要你确认下一步", ts=1.0)]
    st.ask = {"question": "这一步要怎么做？", "options": list(options),
              "sel": int(sel), "allow_input": True}
    return st


def _ask_app(options, sel=0):
    app, _client, _term = _app(size=(100, 30))
    app.st = _ask_state(options, sel)
    return app


# ══════════════════════════════════════════════════════
# R3：提问面板按钮唯一来源 + 两种动作语义分离
# ══════════════════════════════════════════════════════
def t_r3_zh():
    print("\n[R3-zh] 中文：服务端「跳过」是回答，内置按钮是「跳过此问」")
    i18n.set_language("zh", persist=False)
    labels = PV.ask_labels({"options": ["继续", "跳过"]})
    check("标签 = 服务端选项原样 + 内置末位按钮",
          labels == ["继续", "跳过", "跳过此问"], labels)
    check("服务端「跳过」提交答案仍是「跳过」",
          PV.ask_value({"options": ["继续", "跳过"]}, "跳过") == "跳过")
    check("内置「跳过此问」提交空答案",
          PV.ask_value({"options": ["继续", "跳过"]}, "跳过此问") == "")

    st = _ask_state(["继续", "跳过"])
    for cols in (60, 80):
        txt = _frame_text(st, cols, 20)
        check("%d 列：面板里「[ 跳过 ]」恰 1 个" % cols,
              txt.count("[ 跳过 ]") == 1, txt.count("[ 跳过 ]"))
        check("%d 列：面板里「跳过此问」恰 1 个" % cols,
              txt.count("[ 跳过此问 ]") == 1, txt.count("[ 跳过此问 ]"))

    app = _ask_app(["继续", "跳过"])
    app.st.ask["sel"] = 1
    check("选中服务端「跳过」→ _ask_selected() == '跳过'",
          app._ask_selected() == "跳过", repr(app._ask_selected()))
    app.st.ask["sel"] = 2
    check("选中内置「跳过此问」→ _ask_selected() == ''",
          app._ask_selected() == "", repr(app._ask_selected()))

    # 撞名兜底：服务端选项里本来就有「跳过此问」
    clash = {"options": ["继续", "跳过此问"]}
    labels2 = PV.ask_labels(clash)
    check("撞名兜底：标签无重名", len(set(labels2)) == len(labels2), labels2)
    check("撞名兜底：内置按钮加序号「跳过此问 2」",
          labels2[-1] == "跳过此问 2", labels2)
    check("撞名兜底：服务端那条「跳过此问」不被吞成空答案",
          PV.ask_value(clash, "跳过此问") == "跳过此问")
    check("撞名兜底：末位内置按钮仍提交空答案",
          PV.ask_value(clash, labels2[-1]) == "")


def t_r3_en():
    print("\n[R3-en] 英文：内置按钮 = Skip question，服务端选项原样")
    i18n.set_language("en", persist=False)
    labels = PV.ask_labels({"options": ["继续", "跳过"]})
    check("标签末位是「Skip question」", labels[-1] == "Skip question", labels)
    check("服务端选项逐字保留", labels[:2] == ["继续", "跳过"], labels)
    check("en 内置按钮提交空答案",
          PV.ask_value({"options": ["继续", "跳过"]}, "Skip question") == "")

    st = _ask_state(["继续", "跳过"])
    for cols in (60, 80):
        txt = _frame_text(st, cols, 20)
        check("%d 列：en 「[ 跳过 ]」恰 1 个" % cols,
              txt.count("[ 跳过 ]") == 1, txt.count("[ 跳过 ]"))
        check("%d 列：en 「Skip question」恰 1 个" % cols,
              txt.count("[ Skip question ]") == 1,
              txt.count("[ Skip question ]"))

    app = _ask_app(["继续", "跳过"])
    app.st.ask["sel"] = 1
    check("en 选中服务端「跳过」→ '跳过'",
          app._ask_selected() == "跳过", repr(app._ask_selected()))
    app.st.ask["sel"] = 2
    check("en 选中内置按钮 → ''",
          app._ask_selected() == "", repr(app._ask_selected()))
    i18n.reset_override()


# ══════════════════════════════════════════════════════
# R2：footer 会话名跟剩余空间走，不再有 96 列硬门槛
# ══════════════════════════════════════════════════════
def t_r2():
    print("\n[R2] footer 会话名：放得下就显示（不再卡 96 列）")
    st = V.State()
    st.session = "sess-alpha"
    st.msgs = [V.Msg("assistant", "x", ts=1.0)]
    for cols, rows in ((80, 24), (95, 24), (100, 30), (200, 50)):
        fr = V.render_frame(st, cols, rows)
        last = plain(fr[-1])
        check("%d 列 footer 显示会话名" % cols, "sess-alpha" in last,
              repr(last.rstrip()))
        check("%d 列每行 dw == cols" % cols,
              all(dw(ln) == cols for ln in fr))

    # 窄屏：放得下就截断显示（不是整段吞掉），且不越界
    st40 = V.State()
    st40.session = "sess-alpha"
    st40.msgs = [V.Msg("assistant", "x", ts=1.0)]
    fr40 = V.render_frame(st40, 40, 20)
    check("40 列放得下就显示（可截断）", "sess" in plain(fr40[-1]),
          repr(plain(fr40[-1]).rstrip()))
    check("40 列每行 dw == cols", all(dw(ln) == 40 for ln in fr40))

    # 放不下就不放：右侧上下文条 + 长工作区路径把空间占满
    stc = V.State()
    stc.session = "sess-alpha"
    stc.msgs = [V.Msg("assistant", "x", ts=1.0)]
    stc.cwd = "E:/very/deep/nested/workspace/path/that/is/long"
    stc.ctx_chars = 120000
    stc.ctx_budget = 200000
    stc.ctx_ratio = 60.0
    for cols, rows in ((40, 20), (80, 24), (95, 24)):
        fr = V.render_frame(stc, cols, rows)
        last = plain(fr[-1])
        check("%d 列放不下就不放（不硬塞会话名）" % cols,
              "sess-alpha" not in last, repr(last.rstrip()))
        check("%d 列右侧上下文条仍完整" % cols, "60%" in last,
              repr(last.rstrip()))
        check("%d 列每行 dw == cols" % cols,
              all(dw(ln) == cols for ln in fr))


# ══════════════════════════════════════════════════════
# B-04：_ask_labels 无重名（渲染/提交共用同一份）
# ══════════════════════════════════════════════════════
def t_b04():
    print("\n[B-04] _ask_labels 与渲染同源、无重名")
    i18n.set_language("zh", persist=False)
    app = _ask_app(["继续", "跳过"])
    labels = app._ask_labels()
    check("App._ask_labels 无重名", len(set(labels)) == len(labels), labels)
    check("App._ask_labels 末位 = 渲染末位",
          labels[-1] == PV.ask_labels(app.st.ask)[-1], labels)
    check("App._ask_value 与 PV.ask_value 同口径",
          app._ask_value(labels[-1]) == "" and app._ask_value("跳过") == "跳过")
    i18n.reset_override()


# ══════════════════════════════════════════════════════
# B-02：弹窗按下后登记 _press_click，配对抬起被吞掉
# ══════════════════════════════════════════════════════
def t_b02():
    print("\n[B-02] popup 按下+抬起只动作一次（底层不被二次点击）")
    app, _client, _term = _app(size=(120, 40))
    app.st.msgs = [V.Msg("assistant", "hi", ts=1.0)]
    app._open_effort_popup()
    check("弹窗已打开", bool(app.st.popup), app.st.popup and app.st.popup.get("kind"))
    cols, rows = app._size()
    hm = V.popup_hit_map(app.st, cols, rows)
    check("弹窗命中图有条目", bool(hm.regions), len(hm.regions))
    if not hm.regions:
        return
    r = hm.regions[0]
    x, y = (r.x0 + r.x1) // 2, r.y0

    calls = []
    _orig_click = app._click

    def _spy(cx, cy):
        calls.append((cx, cy))
        return _orig_click(cx, cy)

    app._click = _spy
    app.handle_key(("mouse_click", x, y))
    check("按下后弹窗关闭（选项生效）", app.st.popup is None, app.st.popup)
    press = getattr(app, "_press_click", None)
    check("按下后登记 _press_click 且坐标一致",
          bool(press) and abs(int(press[0]) - x) <= 1
          and abs(int(press[1]) - y) <= 1, press)
    app.handle_key(("mouse_release", x, y))
    check("配对抬起不再触发 _click（底层无二次动作）", calls == [], calls)
    check("抬起后 _press_click 已消费", not getattr(app, "_press_click", None))

    # 兼容保留：只有抬起（没有 mouse_click）的终端仍要分发一次
    calls2 = []

    def _spy2(cx, cy):
        calls2.append((cx, cy))
        return _orig_click(cx, cy)

    app._click = _spy2
    app.handle_key(("mouse_release", x, y + 2))
    check("只发抬起仍兜底分发一次", len(calls2) == 1, calls2)


# ══════════════════════════════════════════════════════
# R1：data_table 工具卡标题只出现一次（摘要行），正文不再重复
# ══════════════════════════════════════════════════════
def t_r1():
    """[2026-11-08 R1] 有 title 的 data_table 卡：标题在摘要行出现一次，
    正文表格前不再重复画同一串（修复前 60 列实测相邻两行都是「销售报表」）。"""
    print("\n[R1] data_table 标题不重复渲染")
    app, _client, _term = _app(size=(60, 20))
    app.st.msgs = [V.Msg("tool", name="data_table", ok=True,
                         args={"title": "销售报表",
                               "headers": ["地区", "销量"],
                               "rows": [["华东", 10]]})]
    body = "\n".join(plain(x) for x in V.render_frame(app.st, 60, 20))
    check("标题只出现一次", body.count("销售报表") == 1,
          body.count("销售报表"))
    check("表格本身仍被渲染", "地区" in body and "华东" in body)

    # 无 title：摘要行退化成「表格 N 行 × M 列」，正文不该再多一行空标题
    app2, _c2, _t2 = _app(size=(60, 20))
    app2.st.msgs = [V.Msg("tool", name="data_table", ok=True,
                          args={"headers": ["地区"], "rows": [["华东"]]})]
    body2 = "\n".join(plain(x) for x in V.render_frame(app2.st, 60, 20))
    check("无 title 时只显示一次尺寸摘要",
          body2.count("表格 1 行 × 1 列") == 1,
          body2.count("表格 1 行 × 1 列"))


def main():
    print("=" * 60)
    print("TUI 显示缺陷回归（R1 / R2 / R3 / B-02 / B-04）")
    t_r1()
    t_r3_zh()
    t_r3_en()
    t_r2()
    t_b04()
    t_b02()
    print("\n" + "=" * 60)
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        sys.exit(1)
    print("全部通过")
    sys.exit(0)


if __name__ == "__main__":
    main()
