# -*- coding: utf-8 -*-
"""TUI 视觉层次：平面风格不画边框，用「底色明度差」分层。

[2026-10-22 用户要求「tui 界面平面风格，但是要有层次感」]
实现口径（`ui_spec.BG_ROLES` / `_LIGHT_BG`）：
    canvas（页面底） < sunken（footer/分隔带） < surface（输入框/侧栏）
    < elevated（对话框/弹窗/悬浮菜单）
暗色与亮色主题都保持这个方向（亮色：越浮起越白）。这个测试钉住：

  1. 四个层级存在，且明度严格递增（两套主题都成立）；
  2. 渲染结果里各区域确实使用了对应层级（不是只定义不用）；
  3. 切换主题后层级色跟着换，切回暗色能还原。

运行：python tests/tui_depth_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

from xlly_harness.cli import ui_spec as U      # noqa: E402
from xlly_harness.cli import tui_app as V      # noqa: E402

FAILS = []
TIERS = ("canvas", "sunken", "surface", "elevated")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _lum(rgb):
    r, g, b = rgb
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _eff_rgb(role):
    """当前主题下实际生效的背景 RGB（truecolor 档从 SGR 参数反推）。"""
    p = U.color_params(role, bg=True)
    if len(p) >= 5 and p[1] == "2":
        return (int(p[2]), int(p[3]), int(p[4]))
    return U.BG_ROLES[role]["rgb"]


def _seq(role):
    return U._sgr(None, bg=role)


def _bg_token(role):
    """当前主题下背景色的 SGR 片段（不带 ESC/[），兼容 fg+bg 合并序列。"""
    p = U.color_params(role, bg=True)
    if len(p) >= 5 and p[1] == "2":
        return "48;2;%s;%s;%s" % (p[2], p[3], p[4])
    return ""


def _has(frame, role):
    tok = _bg_token(role)
    return bool(tok) and any(tok in ln for ln in frame)


def _first_bg(ln):
    """这一行最先出现的背景层（同一 SGR 里 fg 在前、bg 在后，按位置取最早）。"""
    head = ln[:160]
    best = None
    for role in TIERS:
        tok = _bg_token(role)
        i = head.find(tok) if tok else -1
        if i >= 0 and (best is None or i < best[0]):
            best = (i, role)
    return best[1] if best else ""


def main():
    old_theme = U.theme_name() if hasattr(U, "theme_name") else "dark"
    try:
        for theme in ("dark", "light"):
            print("\n[T1] %s 主题：底层级存在且明度递增" % theme)
            U.set_theme(theme)
            vals = []
            for role in TIERS:
                ok = role in U.BG_ROLES
                check("%s 在 BG_ROLES 里" % role, ok)
                if not ok:
                    continue
                rgb = _eff_rgb(role)
                spec = U.color_params(role, bg=True)
                check("%s 有实际背景色" % role, bool(spec), spec)
                vals.append((role, _lum(rgb)))
            if len(vals) == 4:
                order = [r for r, _ in vals]
                lums = [v for _, v in vals]
                check("明度严格递增 %s" % " < ".join(order),
                      all(lums[i] < lums[i + 1]
                          for i in range(len(lums) - 1)),
                      [round(x, 1) for x in lums])

        print("\n[T2b] 正文只有一种底色：block.* 与 canvas 同色")
        # [2026-10-26 用户反馈「终端颜色修改后背景不一样」] 块级彩色底会让
        # 用户/思考/工具段出现深浅不同的横带；现在统一成 canvas，只靠左侧
        # 模式色轨、■ 与 Thought 标记区分说话人。这里钉住「块底 == 画布底」。
        _blocks = ("block.user", "block.thinking", "block.tool",
                   "block.result", "block.notice", "block.warn",
                   "block.error")
        for theme in ("dark", "light"):
            U.set_theme(theme)
            def _eff(role):
                return tuple(U._THEME_BG.get(role, {}).get("rgb")
                             or U.BG_ROLES[role]["rgb"])
            _c = _eff("canvas")
            bad = [r for r in _blocks if _eff(r) != _c]
            check("%s：块底与 canvas 一致" % theme, not bad, bad)
        U.set_theme("dark")

        print("\n[T2] 对话页：正文 canvas / 输入框 surface / footer sunken")
        U.set_theme("dark")
        st = V.build_mock("chat")
        frame = V.render_frame(st, 100, 30)
        check("有 canvas 层", _has(frame, "canvas"))
        check("有 surface 层（输入框/用户块）", _has(frame, "surface"))
        check("有 sunken 层（footer）", _has(frame, "sunken"))
        check("最后一行是 sunken footer",
              _first_bg(frame[-1]) == "sunken", _first_bg(frame[-1]))
        # [2026-10-26 用户反馈「背景不一样」] 每行必须铺满真实列宽：只要短一列，
        # Terminal.draw 的 \x1b[2K 就会让那一列露出终端自己的底色。
        from xlly_harness.cli.widths import dw as _dw
        _widths = sorted({_dw(ln) for ln in frame})
        check("每行都铺满 100 列（不露终端底色）", _widths == [100], _widths)

        print("\n[T3] 对话框：整体抬到 elevated 层")
        st2 = V.build_mock("sessions")
        frame2 = V.render_frame(st2, 100, 30)
        check("对话框有 elevated 层", _has(frame2, "elevated"))
        body = [ln for ln in frame2[:-1] if V.U.plain(ln).strip()]
        # 平面分层：整行先是 canvas 边距，面板本体 elevated —— 两者都要在
        elevated = sum(1 for ln in body if _has([ln], "elevated"))
        margins = sum(1 for ln in body if _first_bg(ln) == "canvas")
        check("对话框面板本体在 elevated 上", elevated >= 3, elevated)
        check("对话框两侧边距留在 canvas 上", margins >= 3, margins)
        # [2026-11-03 修·过期契约] 2026-10-29 用户要求「最大化利用终端窗口」，
        # 面板宽度从 88% 调到 94%（260 列时两侧各留 8 列）。原断言按 88% 写死
        # `110 列 -> <=100`；现在按现行契约断言「仍不铺满且两侧留边」。
        _dw110 = V.dialog_panel_width(110)
        check("面板刻意不铺满（留浮层感且留边）",
              100 <= _dw110 < 110 and (110 - _dw110) >= 6, _dw110)
        check("窄屏仍保留最小可用宽度",
              V.dialog_panel_width(40) >= 24, V.dialog_panel_width(40))
        check("对话框底部仍是 sunken footer",
              _first_bg(frame2[-1]) == "sunken", _first_bg(frame2[-1]))

        print("\n[T4] 按钮小弹窗：也是 elevated 层")
        st3 = V.State()
        st3.msgs = [V.Msg("user", "hi")]
        st3.popup = {"kind": "preset", "title": "预设",
                     "items": [{"label": "默认"}, {"label": "高"}],
                     "sel": 0, "anchor": 10, "min_w": 10}
        frame3 = V.render_frame(st3, 100, 30)
        check("弹窗有 elevated 层", _has(frame3, "elevated"))

        print("\n[T6] 侧栏分隔带是 sunken 凹槽（底-槽-面三段）")
        st4 = V.build_mock("chat")
        st4.sidebar = True
        st4.sidebar_data = {"plan": {"goal": "测试"}}
        frame4 = V.render_frame(st4, 120, 30)
        rule = V._box_v()
        # 分隔带同一行里既有 sunken 凹槽、又有侧栏的 surface；正文行只有
        # canvas+surface（用户块/输入框），用它把分隔带挑出来。
        sep_lines = [ln for ln in frame4
                     if rule in V.U.plain(ln) and _has([ln], "sunken")]
        check("找到侧栏分隔带", bool(sep_lines), len(sep_lines))
        check("分隔带是 sunken 凹槽", bool(sep_lines))

        print("\n[T7] 底部面板是 surface 卡片（浮在正文上）")
        st5 = V.State()
        st5.msgs = [V.Msg("user", "hi")]
        st5.plan_pending = {"goal": "修表格错位", "plan": "1) 改错别字",
                            "steps": 2, "sel": 0}
        frame5 = V.render_frame(st5, 100, 30)
        hit = [ln for ln in frame5 if "计划待批准" in V.U.plain(ln)]
        check("找到计划面板", bool(hit), len(hit))
        if hit:
            check("计划面板在 surface 层", _has([hit[0]], "surface"))

        print("\n[T5] 切主题后层级色跟着换、能切回")
        dark_seq = {r: _seq(r) for r in TIERS}
        U.set_theme("light")
        light_seq = {r: _seq(r) for r in TIERS}
        check("亮色层色与暗色不同",
              all(dark_seq[r] != light_seq[r] for r in TIERS),
              {r: (dark_seq[r] != light_seq[r]) for r in TIERS})
        vals = [(r, _lum(_eff_rgb(r))) for r in TIERS]
        check("亮色仍明度递增",
              all(vals[i][1] < vals[i + 1][1] for i in range(len(vals) - 1)),
              [round(v, 1) for _r, v in vals])
    finally:
        U.set_theme(old_theme)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("TUI 视觉层次测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
