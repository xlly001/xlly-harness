# -*- coding: utf-8 -*-
"""语义色表 / 图标注册表 / 选中配色 的硬门槛自检。

[2026-11-07 用户定的验收门槛]
  ① 每个已注册工具都有显式图标，且全局唯一；
  ② 每个图标字符宽度为 1（Narrow/Ambiguous 按窄算）；
  ③ 每个角色在深/浅主题都有显式色值，同屏内容角色两两不同色；
  ④ 选中态只改背景，前景逐字保留；底色按档位候选挑选且不与前景同 RGB。

运行：python tests/tui_semantic_color_icon_test.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

from xlly_harness.cli import tui_icons as I      # noqa: E402
from xlly_harness.cli import tui_roles as R      # noqa: E402
from xlly_harness.cli import ui_spec as U        # noqa: E402
from xlly_harness.cli.tui_frame import _sel_at_cols  # noqa: E402
from xlly_harness.cli import tui_frame as F        # noqa: E402
from xlly_harness.cli.tui_text import _fill_bg, _p   # noqa: E402
from xlly_harness.tools import registry          # noqa: E402

FAILS = []

#: 同一屏内可能同时出现的内容角色（做撞色审计的集合）。
CONTENT = [
    "block.user", "block.assistant", "block.thinking", "block.tool",
    "block.result", "block.notice", "block.warn", "block.error",
    "block.plan", "block.approval", "diff.add", "diff.del",
]

#: 界面 chrome（状态行/模式标签）：允许近似的低饱和，不参与内容撞色门槛。
CHROME = ["block.meta", "mode.build", "mode.plan", "mode.goal",
          "mode.chat", "hud.key", "hud.val"]

#: 内容角色之间的最小 RGB 欧氏距离；低于 20 视为「同屏分不清」。
MIN_DIST = 20.0


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _tools():
    registry._ensure_builtin_loaded()
    # 统一走 list_all_names()：`list_names()` 是「当前已加载工具的 schema 名」，
    # 数量随导入路径变化，不能当作注册表全量。
    return registry.list_all_names()


def _rgb(role, theme):
    return tuple(U.ROLES[role]["rgb"] if theme == "dark"
                 else U._LIGHT_FG[role][0])


def _dist(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def _fg_seqs(s):
    """抽出这条行里的前景 SGR（truecolor / 256 / 16 三档）。"""
    return re.findall(
        r"\x1b\[(?:38;[25];[0-9;]+|(?:1;)?(?:3[0-7]|9[0-7]))m", s)


def main():
    print("== 图标注册表 ==")
    names = _tools()
    check("注册工具总数 == 604", len(names) == 604, len(names))
    fallback = [n for n in names if not I._is_explicit(n)]
    check("每把工具都有显式图标（兜底清零）", not fallback, fallback[:20])
    icons = {n: I.icon_for(n) for n in names}
    check("图标全局唯一",
          len(set(icons.values())) == len(names),
          (len(set(icons.values())), len(names)))
    check("图标为双字符组合",
          all(len(v) == 2 for v in icons.values()),
          [v for v in icons.values() if len(v) != 2][:8])
    bad_char = [(n, ch) for n, ic in icons.items() for ch in ic
                if not I._narrow_ok(ch)]
    check("每个图标字符窄宽（East Asian Width）", not bad_char, bad_char[:8])
    bad_w = [(n, ic) for n, ic in icons.items() if U.dw(ic) != 2]
    check("图标渲染宽度恰为 2 列", not bad_w, bad_w[:8])
    bad_block = [(k, v) for k, v in I.BLOCK_ICONS.items()
                 if len(v) != 1 or not I._narrow_ok(v) or U.dw(v) != 1]
    check("消息块图标为单列字符", not bad_block, bad_block)
    check("块图标不与工具域符号冲突",
          not (set(I.BLOCK_ICONS.values()) & set(I.DOMAIN_GLYPHS.values())),
          sorted(set(I.BLOCK_ICONS.values()) & set(I.DOMAIN_GLYPHS.values())))

    print("== 语义色表 ==")
    roles = set(U.ROLES)
    check("角色表非空", len(roles) >= 30, len(roles))
    miss_dark = sorted(r for r in roles if not U.ROLES[r].get("rgb"))
    miss_light = sorted(roles - set(U._LIGHT_FG))
    check("深色主题每角色都有显式色值", not miss_dark, miss_dark)
    check("浅色主题每角色都有显式色值", not miss_light, miss_light)
    U.UNKNOWN_ROLES.clear()
    for _r in roles:
        U._role(_r)
    check("所有角色解析都不落兜底", not U.UNKNOWN_ROLES,
          sorted(U.UNKNOWN_ROLES))

    print("== 选中态配色 ==")
    check("sel 不是前景角色（选中底不会被当文字色）", "sel" not in roles)
    # [2026-11-08 用户定死·选中色回橙] 深色主题深橙 #8F4A0C、浅色主题浅橙 #F0B27A。
    # 这里守用户拍板的**色值契约**与可读性下界，不守实现细节：
    #   · 色值必须等于确认值（防止再被顺手改回灰/亮橙）；
    #   · 不被任何前景角色占用（否则选中行会出现字底同色）；
    #   · 压得住正文（text）与实底胶囊字（sel.text）≥ 4.5:1；
    #   · 与各自 canvas 有明显差异（选中行才看得出来）。
    # 16 档只守声明的降级色号（候选池自适应由下方「按档位选底」段覆盖）。
    EXPECT_SEL = {"dark": (0x8F, 0x4A, 0x0C), "light": (0xF0, 0xB2, 0x7A)}
    for theme in ("dark", "light"):
        U.set_theme(theme)
        sel = (tuple(U.BG_ROLES["sel"]["rgb"]) if theme == "dark"
               else tuple(U._LIGHT_BG["sel"][0]))
        check("%s 主题 sel 为用户确认的橙色" % theme,
              sel == EXPECT_SEL[theme], sel)
        check("%s 主题 sel 16 档声明为 43" % theme,
              (U.BG_ROLES["sel"]["ansi16"] if theme == "dark"
               else U._LIGHT_BG["sel"][1]) == "43")
        fgs = [_rgb(r, theme) for r in roles]
        check("%s 主题 sel 不被任何前景使用" % theme, sel not in fgs)
        for fg_role in ("text", "sel.text"):
            _c = U.contrast(sel, _rgb(fg_role, theme))
            check("%s 主题 sel 压 %s 对比度 ≥ 4.5" % (theme, fg_role),
                  _c >= 4.5, round(_c, 3))
        _canvas = (U.BG_ROLES["canvas"]["rgb"] if theme == "dark"
                   else U._LIGHT_BG["canvas"][0])
        check("%s 主题 sel 与 canvas 可区分（距离≥%d）"
              % (theme, int(MIN_DIST)),
              _dist(sel, tuple(_canvas)) >= MIN_DIST,
              round(_dist(sel, tuple(_canvas)), 1))

    print("== 同屏撞色 ==")
    for theme in ("dark", "light"):
        U.set_theme(theme)
        dups = {}
        for r in CONTENT:
            dups.setdefault(_rgb(r, theme), []).append(r)
        same = [v for v in dups.values() if len(v) > 1]
        check("%s 主题同屏内容角色无同色" % theme, not same, same)
        close = [(round(_dist(_rgb(a, theme), _rgb(b, theme)), 1), a, b)
                 for i, a in enumerate(CONTENT)
                 for b in CONTENT[i + 1:]
                 if _dist(_rgb(a, theme), _rgb(b, theme)) < MIN_DIST]
        check("%s 主题同屏内容角色两两可分（距离≥%d）"
              % (theme, int(MIN_DIST)), not close, close)

    print("== 选中：前景不变 / 按档位选底 / 三档降级 ==")
    prev_color = os.environ.get("XLLY_CLI_COLOR")
    try:
        for lv in ("truecolor", "256", "16"):
            os.environ["XLLY_CLI_COLOR"] = lv
            for theme in ("dark", "light"):
                U.set_theme(theme)
                ln = _p("Thought: 正在核对", "block.thinking")
                hv = _fill_bg(ln, "block.hover", 40)
                sv = _sel_at_cols(ln, 1, 8)
                fg = _fg_seqs(ln)
                check("%s/%s 悬停不改前景" % (lv, theme),
                      bool(fg) and all(x in hv for x in fg), fg)
                check("%s/%s 选中不改前景" % (lv, theme),
                      bool(fg) and all(x in sv for x in fg), fg)
                check("%s/%s 选中不退回反显" % (lv, theme),
                      "\x1b[7m" not in sv)
                # [2026-11-08 选中底自适应] 底色不再固定 `sel` 角色，改由
                # 带内前景集合挑选；这里守「已下发 + 不与前景同 RGB」。
                _bg = ""
                for _m in re.finditer(r"\x1b\[([0-9;]*)m", sv):
                    _c = F._bg_from_sgr(_m.group(1))
                    if _c:
                        _bg = _c
                        break
                check("%s/%s 选中底已下发（按带内前景挑选）" % (lv, theme),
                      bool(_bg), sv[:24])
                _fgcode = F._fg_from_sgr(fg[0][2:-1]) if fg else ""
                check("%s/%s 选中底不与前景同 RGB" % (lv, theme),
                      F._code_rgb(_bg) is not None
                      and F._code_rgb(_bg) != F._code_rgb(_fgcode),
                      (_bg, _fgcode, sv[:24]))
                if lv == "16":
                    _ok16 = {str(n) for n in list(range(40, 48))
                             + list(range(100, 108))}
                    check("%s/%s 16 档选中底来自 40–47 / 100–107" % (lv, theme),
                          _bg in _ok16, _bg)
    finally:
        if prev_color is None:
            os.environ.pop("XLLY_CLI_COLOR", None)
        else:
            os.environ["XLLY_CLI_COLOR"] = prev_color

    print("== 主题切换缓存 ==")
    os.environ["XLLY_CLI_COLOR"] = "truecolor"
    U.set_theme("dark")
    _dark_sel = R.bg_seq("selection")
    U.set_theme("light")
    _light_sel = R.bg_seq("selection")
    check("切主题后选中底色跟着重算", _dark_sel != _light_sel,
          (_dark_sel, _light_sel))
    U.set_theme("dark")

    print()
    if FAILS:
        print("FAILED: %d" % len(FAILS))
        for n in FAILS:
            print("  - " + n)
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
