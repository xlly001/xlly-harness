# -*- coding: utf-8 -*-
"""TUI v2 chrome 不变量：footer 贴底 / composer 不被吃掉 / 小终端不丢底部。

[2026-10-25 新增 · 用户反馈「回看时底部/输入框消失」]

根因不是滚动偏移（no-op 已由 300 帧矩阵排除），而是两条**裁剪方向**错误：
  1. `render_frame` 内部按 ≥12 行排版，再用 `frame[:real_rows]` 从**头部**裁
     → 真实终端 <12 行时底部锚定的 composer + footer 被整段切掉；
  2. `_render_frame_inner` 的 `left_rows[:rows-1]` 从**尾部**裁
     → 面板（ask/plan）一高，composer 状态行被静默丢弃，footer 反而幸存。

本测试钉死三条不变量（任何裁剪路径都不许破坏）：
  A. `len(frame) == max(1, rows)`（小终端也要占满）
  B. 末行是 footer（含 workspace 标签 / 面板提示），任何滚动位置都成立
  C. composer 状态行（Build/Shell 模式行）在帧内 —— 用户必须看得见输入框

注意口径：**rows≥12 的部分今天本来就绿**，它们的价值是防回归；
真正有判别力的是 `rows<12` 与「面板膨胀」两组用例（修复前必红）。
运行：PYTHONIOENCODING=utf-8 python tests/tui_footer_anchor_test.py
"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.cli import tui_app as T  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _plain(frame):
    return [U.plain(ln).rstrip() for ln in frame]


def _state(ask=None, plan=None, composer=""):
    st = T.build_mock("chat")
    st.streaming = False
    st.composer = composer
    st.cur = len(composer)
    if ask:
        st.ask = ask
    if plan:
        st.plan_pending = plan
    return st


def _is_footer(line):
    return ("xlly-harness" in line or "default" in line
            or "面板" in line)


def _has_composer_state(plain):
    return any("Build" in ln or "Shell" in ln or "预设" in ln for ln in plain)


#: rows < 12 是历史盲区（tui_render_test 最小 40×12）。
SMALL = [(40, 6), (40, 8), (40, 10), (40, 11), (60, 8), (80, 11)]
NORMAL = [(40, 12), (60, 20), (80, 24), (100, 30), (120, 40)]


# ══════════════════════════════════════════════════════
# T1 小终端：底部锚定（修复前 rows<12 必红）
# ══════════════════════════════════════════════════════
def t1_small_terminal():
    print("\n[T1] rows<12：帧高=rows + footer 贴底 + composer 仍在")
    for cols, rows in SMALL:
        st = _state()
        fr = T.render_frame(st, cols, rows)
        plain = _plain(fr)
        check("%dx%d 帧高=rows" % (cols, rows), len(fr) == rows, len(fr))
        check("%dx%d 末行是 footer" % (cols, rows),
              bool(plain) and _is_footer(plain[-1]), plain[-1][:40] if plain else "")
        check("%dx%d composer 可见" % (cols, rows),
              _has_composer_state(plain),
              [ln[:30] for ln in plain[-3:]])


# ══════════════════════════════════════════════════════
# T2 任意滚动位置都不许动 chrome
# ══════════════════════════════════════════════════════
def t2_scroll_positions():
    print("\n[T2] follow / 回看顶 / 回看底：footer 恒在末行、composer 恒可见")
    for cols, rows in NORMAL:
        for tag, follow, vtop in (("follow", True, 0),
                                  ("top", False, 0),
                                  ("mid", False, 20),
                                  ("bottom", False, 10 ** 6)):
            st = _state()
            st.follow, st.view_top = follow, vtop
            fr = T.render_frame(st, cols, rows)
            plain = _plain(fr)
            check("%dx%d %s 帧高=rows" % (cols, rows, tag), len(fr) == rows,
                  len(fr))
            check("%dx%d %s footer 贴底" % (cols, rows, tag),
                  _is_footer(plain[-1]), plain[-1][:40])
            check("%dx%d %s composer 可见" % (cols, rows, tag),
                  _has_composer_state(plain))


# ══════════════════════════════════════════════════════
# T3 底部面板膨胀（修复前 40×12 + 长提问 必红）
# ══════════════════════════════════════════════════════
def t3_panel_overflow():
    print("\n[T3] ask/plan 面板 + 多行输入：不许把 composer 顶掉")
    ask = {"question": "问" * 400, "options": [{"label": "是"}, {"label": "否"}]}
    plan = {"goal": "把 TUI 底部修好", "steps": ["定位", "修", "回归", "发版"]}
    long_input = "这是一段很长的输入 " * 8
    for cols, rows in ((40, 12), (40, 13), (60, 15), (80, 20)):
        for tag, kw in (("ask", {"ask": ask}),
                        ("ask+plan", {"ask": ask, "plan": plan})):
            st = _state(composer=long_input, **kw)
            fr = T.render_frame(st, cols, rows)
            plain = _plain(fr)
            check("%dx%d %s 帧高=rows" % (cols, rows, tag), len(fr) == rows,
                  len(fr))
            check("%dx%d %s footer 贴底" % (cols, rows, tag),
                  _is_footer(plain[-1]), plain[-1][:40])
            check("%dx%d %s composer 未丢" % (cols, rows, tag),
                  _has_composer_state(plain),
                  [ln[:24] for ln in plain[-3:]])


# ══════════════════════════════════════════════════════
# T4 host.size 必须如实上报（不许向上夹到 40×12）
# ══════════════════════════════════════════════════════
def t4_real_size():
    print("\n[T4] host.size() 如实上报小终端尺寸")
    from xlly_harness.cli.tui.terminal import host as H

    class _T(object):
        pass

    class _FakeOS(object):
        @staticmethod
        def get_terminal_size():
            return type("S", (), {"columns": 30, "lines": 8})()

    real = H.os.get_terminal_size
    from xlly_harness.utils import os_compat
    real_w = os_compat.get_terminal_width
    try:
        H.os.get_terminal_size = _FakeOS.get_terminal_size
        # 列宽可能来自 COLUMNS 环境变量，这里一并打桩，只验「如实上报」本身。
        os_compat.get_terminal_width = lambda default=0: 0
        c, r = H.size(_T())
        check("30x8 → 如实返回", (c, r) == (30, 8), (c, r))
    finally:
        H.os.get_terminal_size = real
        os_compat.get_terminal_width = real_w


# ══════════════════════════════════════════════════════
# T5 任意尺寸不超宽（裁剪改动不许带出超宽行）
# ══════════════════════════════════════════════════════
def t5_width():
    print("\n[T5] 所有尺寸：每行显示宽度 ≤ cols")
    for cols, rows in SMALL + NORMAL:
        fr = T.render_frame(_state(), cols, rows)
        over = [U.dw(ln) for ln in fr if U.dw(ln) > cols]
        check("%dx%d 不超宽" % (cols, rows), not over, over[:3])


# ══════════════════════════════════════════════════════
# T6 几何收口：tui_box 新实现 vs 原手算式（差必须为 0）
# ══════════════════════════════════════════════════════
def t6_geometry_parity():
    """[2026-11-10 TUI 几何收口] 底栏几何切到 tui_box 的等价性对照。

    左预算：60/80/100/120/160/200 × 自定义 statusline 开/关，逐档打印
    旧值/新值/差；行号几何：6 档高度 + 4..400 行全域扫描。
    """
    from xlly_harness.cli.footer_view import Footer
    from xlly_harness.cli.tui_footer_view import (
        _footer_left_budget, _footer_left_budget_legacy, footer_geometry)

    print("\n[T6] 底栏左预算：旧实现 vs 生产实现（tui_box row）")
    print("   cols  statusline  right_w  旧值  新值  差")
    for cols in (60, 80, 100, 120, 160, 200):
        for label, custom in (("关", False), ("开", True)):
            st = _state()
            st.ctx_chars = 235000
            st.ctx_budget = 492000
            st.cwd = "C:\\work\\demo"
            st.statusline = "{cwd} · {ctx}" if custom else ""
            right_w = U.dw(footer_geometry(st, cols)["right"])
            old = _footer_left_budget_legacy(cols, right_w)
            new = _footer_left_budget(cols, right_w)
            print("   %4d  %10s  %7d  %5d  %5d  %+3d"
                  % (cols, label, right_w, old, new, new - old))
            check("底栏 %d 列/%s 预算一致" % (cols, label), new == old,
                  "old=%d new=%d" % (old, new))

    foot = Footer(stream=io.StringIO(), force=True)
    keys = ("scroll_top", "scroll_bot", "sep", "inp", "sta", "hint")
    print("\n[T6b] 底部固定区行号：旧实现 vs 生产实现（tui_box column）")
    print("   rows  scroll_top 旧/新  scroll_bot 旧/新  sep 旧/新  inp 旧/新  sta 旧/新  hint 旧/新")
    for rows in (8, 12, 24, 40, 60, 100):
        old = foot._geom_legacy(rows)
        new = foot._geom(rows)
        diff = tuple(new[k] - old[k] for k in keys)
        print("   %4d  %2d/%2d  %2d/%2d  %2d/%2d  %2d/%2d  %2d/%2d  %2d/%2d"
              % ((rows,) + tuple(v for k in keys for v in (old[k], new[k]))))
        check("行几何 %d 行逐项一致" % rows, diff == (0,) * len(keys), str(diff))

    bad = [(c, rw) for c in range(1, 401)
           for rw in (0, 1, 7, 17, 40, c // 2, max(0, c - 2), c, c + 5)
           if _footer_left_budget(c, rw) != _footer_left_budget_legacy(c, rw)]
    check("左预算 1..400 列全域等价", not bad, str(bad[:5]))
    bad_rows = [r for r in range(4, 401) if foot._geom(r) != foot._geom_legacy(r)]
    check("行几何 4..400 行全域等价", not bad_rows, str(bad_rows[:8]))


def main():
    print("=" * 60)
    print("TUI footer/composer 不变量（底部锚定 + 面板预算）")
    print("=" * 60)
    t1_small_terminal()
    t2_scroll_positions()
    t3_panel_overflow()
    t4_real_size()
    t5_width()
    t6_geometry_parity()
    print("\n" + "=" * 60)
    if FAILS:
        print("[!!] 失败 %d 项：" % len(FAILS))
        for f in FAILS:
            print("     - " + f)
        return 1
    print("[ok] TUI 底部不变量测试全部通过")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                                    # noqa: BLE001
        pass
    sys.exit(main())
