# -*- coding: utf-8 -*-
"""回归测试：侧栏开关（footer 按钮 + 基准宽度不死锁）。

[2026-10-22 新增] 两个起因：
  1. 用户反馈「全屏了但侧边栏没有了」——sidebar_allowed 把「上次打开时的宽度」
     当硬门槛，窗口稍窄就永远打不开，而且 _auto_sidebar 会主动把侧栏关掉。
  2. 用户要求「右侧加一个快捷展开折叠按钮」——以前只有快捷键 Ctrl+X B。

锁住：
  · footer 右端始终有 ‹面板 / 面板› 按钮，任何宽度都画得出来
  · 点 footer 右端能 toggle，点别处不误触
  · 手动打开忽略基准（ignore_base），自动逻辑仍尊重基准
  · 空侧栏给出提示而不是「点了没反应」
"""
import os
import re
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_app as A
from xlly_harness.cli import tui_layout as TL
from xlly_harness.cli import tui_mouse as M
from xlly_harness.cli import tui_loop as L

ok = 0
bad = 0


def check(name, cond, extra=""):
    global ok, bad
    if cond:
        ok += 1
        print("  [ok] %s %s" % (name, extra))
    else:
        bad += 1
        print("  [!!] %s %s" % (name, extra))


def plain(x):
    return re.sub(r"\x1b\[[0-9;]*m", "", x)


class Stub:
    pass


def make_app(cols=120, rows=30, sidebar=False):
    s = Stub()
    s.st = A.State()
    s.st.sidebar = sidebar
    s.st.dialog = None
    s.st.popup = None
    s.st.msgs = []
    s.dirty = False
    s.calls = []
    s._size = lambda: (cols, rows)
    s._toggle_sidebar = lambda: s.calls.append("toggle")
    s._notice = lambda *a, **k: s.calls.append("notice")
    s.handle_key = lambda k: None
    s._sidebar_open_index = lambda i: s.calls.append("open")
    # _click 会继续调这些内部步骤：全部按 MouseMixin 的真实实现绑定，
    # 否则 Stub 上缺方法会直接 AttributeError（等于没测到命中）。
    for _name in ("_click", "_click_chrome", "_click_composer",
                  "_click_conversation", "_click_dialog"):
        setattr(s, _name,
                types.MethodType(getattr(M.MouseMixin, _name), s))
    return s


def parity_sidebar():
    """[2026-11-10 TUI 几何收口] 侧栏宽度：tui_box 新实现 vs 原手算式。

    覆盖 60/80/100/120/160/200 × 侧栏开/关，逐档打印旧值/新值/差；
    差必须为 0。另做 1..400 列全域反例扫描，避免「恰好六档相等」。
    """
    print("\n== 5. 侧栏宽度对照（新实现 vs 旧实现）==")
    print("   cols  开关   旧侧栏  新侧栏  差   旧正文  新正文  差")
    for cols in (60, 80, 100, 120, 160, 200):
        for label, sidebar in (("关", False), ("开", True)):
            st = A.State()
            st.sidebar = sidebar
            st.sidebar_data = {"plan": ["one"]}
            st.sidebar_base_cols = 0
            old_side = TL._sidebar_width_legacy(cols)
            new_side = TL._sidebar_width(cols)
            if TL._use_side(st, cols):
                old_body = cols - (old_side + TL.SIDEBAR_GAP)
            else:
                old_body = cols
            new_body = TL.body_cols(st, cols)
            diff = (new_side - old_side, new_body - old_body)
            print("   %4d  %2s  %6d  %6d  %+3d  %6d  %6d  %+3d"
                  % (cols, label, old_side, new_side, diff[0],
                     old_body, new_body, diff[1]))
            check("侧栏 %d 列/%s 旧新一致" % (cols, label), diff == (0, 0),
                  str(diff))
    bad_cols = [c for c in range(1, 401)
                if TL._sidebar_width(c) != TL._sidebar_width_legacy(c)]
    check("侧栏 1..400 列全域等价", not bad_cols, str(bad_cols[:8]))


def main():
    print("== 1. 侧栏按钮渲染（composer 按钮行，帮助右边）==")
    st = A.State()
    fr = A.render_frame(st, 120, 30)
    last = plain(fr[-1])
    check("footer 不再有侧栏开关", "面板" not in last, "| %s" % last[-24:])
    check("footer 只读信息宽度 = 120", A._dw(fr[-1]) == 120, "-> %d" % A._dw(fr[-1]))
    check("所有行不超宽", all(A._dw(x) <= 120 for x in fr))
    body = "\n".join(plain(x) for x in fr)
    check("composer 有「侧栏」按钮", "侧栏" in body)

    st2 = A.State()
    st2.sidebar = True
    st2.sidebar_data = {"plan": {"goal": "修表格错位"}}
    fr2 = A.render_frame(st2, 200, 30)
    check("展开时侧栏正文出现", "修表格错位" in plain("\n".join(fr2)))
    check("footer 仍无侧栏开关", "面板" not in plain(fr2[-1]))

    fr3 = A.render_frame(A.State(), 60, 24)
    check("60 列 footer 宽度 = 60", A._dw(fr3[-1]) == 60)
    check("60 列不超宽", all(A._dw(x) <= 60 for x in fr3))
    check("60 列正文无侧栏内容",
          "Context" not in "\n".join(plain(x) for x in fr3))

    print("\n== 2. 点击命中（仅 composer 按钮行）==")
    s1 = make_app()
    s1._quick_button = types.MethodType(L.App._quick_button, s1)
    hm = A.composer_hit_map(s1.st, 120, 30)
    reg = next((r for r in hm.regions if r.action == "sidebar"), None)
    check("「侧栏」按钮有命中区", reg is not None, hm.regions[-2:])
    if reg is not None:
        s1._click((reg.x0 + reg.x1) // 2, reg.y0)
    check("点「侧栏」按钮 -> toggle", "toggle" in s1.calls, "-> %s" % s1.calls)
    s2 = make_app()
    s2._click(60, 30)
    check("点 footer -> 不误触", "toggle" not in s2.calls,
          "-> %s" % (s2.calls or "无调用"))
    s3 = make_app()
    s3._click(119, 15)
    check("点正文右侧 -> 不误触", "toggle" not in s3.calls,
          "-> %s" % (s3.calls or "无调用"))

    print("\n== 3. 基准宽度不再死锁 ==")
    stb = A.State()
    stb.sidebar_base_cols = 200
    check("自动：150<基准 -> 不允许", not A.sidebar_allowed(stb, 150))
    check("自动：200=基准 -> 允许", A.sidebar_allowed(stb, 200))
    check("手动：150 仍允许", A.sidebar_allowed(stb, 150, ignore_base=True))
    check("手动：40<最小宽度 -> 拒绝",
          not A.sidebar_allowed(stb, 40, ignore_base=True))
    stc = A.State()
    check("无基准：100 允许", A.sidebar_allowed(stc, 100))
    check("无基准：40 拒绝", not A.sidebar_allowed(stc, 40))

    print("\n== 4. 空侧栏 ==")
    ste = A.State()
    check("空 -> has_content False", not A.sidebar_has_content(ste))
    ste.sidebar_data = {"plan": {"goal": "x"}}
    check("有计划 -> True", A.sidebar_has_content(ste))
    ste.sidebar_data = {"ctx": ["只有上下文"]}
    check("只有 ctx 不算", not A.sidebar_has_content(ste))

    parity_sidebar()

    print("\n结果: %d 通过 / %d 失败" % (ok, bad))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
