# -*- coding: utf-8 -*-
"""CLI 输出规范（ui_spec）单测：能力档位 / 调色板 / 字形 / 宽度 / 折行 / 超链接。

规范见 docs/contracts/CLI-OUTPUT-SPEC.md；本文件钉住「代码侧事实源」的行为，
文档与代码的一致性由 cli_output_spec_doc_test.py 负责。

运行：cd xlly-harness && python tests/cli_ui_spec_test.py
"""
import contextlib
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

from xlly_harness.cli import ui_spec as U  # noqa: E402

FAILS = []
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
OSC_RE = re.compile(r"\x1b\]8;;[^\x07\x1b]*(?:\x07|\x1b\\)")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


@contextlib.contextmanager
def env(**kw):
    old = {}
    for k, v in kw.items():
        old[k] = os.environ.get(k)
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = str(v)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@contextlib.contextmanager
def tty(flag):
    old = U._isatty
    U._isatty = (lambda: True) if flag else (lambda: False)
    try:
        yield
    finally:
        U._isatty = old


CLEAN = dict(XLLY_CLI_COLOR=None, NO_COLOR=None, XLLY_NO_COLOR=None,
             XLLY_FORCE_COLOR=None, TERM=None, COLORTERM=None)


def t1():
    print("T1 能力档位：显式覆盖 > 环境变量 > TERM > TTY > 自动探测")
    with env(**CLEAN):
        with tty(True):
            check("默认自动探测（TTY + NO_COLOR 环境）", U.level() in U._LEVELS)
        with env(XLLY_CLI_COLOR="never"), tty(True):
            check("XLLY_CLI_COLOR=never 关色", U.level() == "none")
        with env(XLLY_CLI_COLOR="256"), tty(False):
            check("显式 256 不依赖 TTY", U.level() == "256")
        with env(XLLY_CLI_COLOR="16"), tty(True):
            check("显式 16", U.level() == "16")
        with env(XLLY_CLI_COLOR="24bit"), tty(False):
            check("显式 truecolor 不依赖 TTY", U.level() == "truecolor")
        with env(NO_COLOR="1", COLORTERM="truecolor"), tty(True):
            check("NO_COLOR 关色", U.level() == "none")
        with env(XLLY_NO_COLOR="1", COLORTERM="truecolor"), tty(True):
            check("XLLY_NO_COLOR 关色", U.level() == "none")
        with env(TERM="dumb", COLORTERM="truecolor"), tty(True):
            check("TERM=dumb 关色", U.level() == "none")
        with env(TERM="xterm-256color", COLORTERM=None), tty(False):
            check("非 TTY 自动关色", U.level() == "none")
        with env(TERM="xterm-256color", COLORTERM="truecolor"), tty(True):
            check("COLORTERM=truecolor -> truecolor", U.level() == "truecolor")
        with env(TERM="xterm-256color", COLORTERM=None), tty(True):
            lv = U.level()
            check("TTY + 256 色 TERM -> 256（Windows 24bit 允许）",
                  lv in ("256", "truecolor"), lv)
        with env(TERM=None, COLORTERM=None), tty(True):
            check("TTY 无 TERM 也有档位（不崩）", U.level() in U._LEVELS)
        with env(XLLY_FORCE_COLOR="1", TERM=None, COLORTERM="truecolor"), tty(False):
            check("XLLY_FORCE_COLOR 可强制", U.level() != "none")
    with env(**CLEAN), tty(True):
        check("level_name 人话", U.level_name() in ("真彩 24bit", "256 色",
                                                   "16 色", "无色"))


def t2():
    print("T2 调色板：角色齐全、颜色码合法、开闭配对")
    check("角色数量 >= 40", len(U.ROLES) >= 40, str(len(U.ROLES)))
    bad = [k for k, v in U.ROLES.items()
           if not (isinstance(v.get("rgb"), tuple) and len(v["rgb"]) == 3
                   and all(isinstance(c, int) and 0 <= c <= 255 for c in v["rgb"])
                   and v.get("desc") and str(v.get("ansi16", "")).isdigit())]
    check("每个角色都有 rgb/desc/ansi16", not bad, ", ".join(bad))
    with env(XLLY_CLI_COLOR="truecolor"):
        for role in U.ROLES:
            seq = U.fg(role)
            if not seq.startswith("\033[38;2;"):
                check("真实色码格式 %s" % role, False, repr(seq))
                return
        check("真彩：全部角色返回 24bit 前景色", True)
        styled = U.style("x", "text", bold=True)
        check("style 段末复位（开=闭）",
              styled.endswith("\033[0m") and styled.count("\033[0m") == 1,
              repr(styled))
        check("style 合并属性与颜色为单条开序列 + 一条复位",
              styled.count("\033[") == 2, repr(styled))
    with env(XLLY_CLI_COLOR="256"):
        check("256 档返回 256 色码", U.fg("text").startswith("\033[38;5;"))
    with env(XLLY_CLI_COLOR="16"):
        check("16 档返回基础 ANSI", U.fg("text") in
              ("\033[37m", "\033[90m", "\033[97m"), repr(U.fg("text")))
    with env(XLLY_CLI_COLOR="never"):
        check("无色档 fg 为空串", U.fg("text") == "")
        check("无色档 style 原样返回", U.style("x", "text", bold=True) == "x")
    check("别名可用", U.fg("body") == U.fg("text") and U.fg("muted") == U.fg("text.dim"))
    # [2026-11-07 修·全彩门槛] 未登记角色不再返回空 SGR（那会显示成终端
    # 默认灰）。新契约：退回正文色并记进 UNKNOWN_ROLES，自检据此判红。
    U.UNKNOWN_ROLES.clear()
    _unknown_sgr = U.fg("no.such.role")
    check("未知角色不崩、退回正文色并留痕",
          _unknown_sgr == U.fg("text")
          and "no.such.role" in U.UNKNOWN_ROLES,
          repr((_unknown_sgr, sorted(U.UNKNOWN_ROLES))))
    U.UNKNOWN_ROLES.clear()
    check("语言映射", U.lang_role("py") == "code.python"
          and U.lang_role("bash") == "code.shell"
          and U.lang_role("json") == "code.data"
          and U.lang_role("") == "code.default")
    check("工具映射", U.tool_role("run_shell") == "tool.cmd"
          and U.tool_role("write_file") == "tool.write"
          and U.tool_role("nope") == "text.dim")


def t3():
    print("T3 字形：Unicode 优先、ASCII 降级、未知项原样返回")
    with env(XLLY_CLI_ASCII=None):
        check("默认给 Unicode rail", U.glyph("rail") == U.GLYPHS["rail"][0])
    with env(XLLY_CLI_ASCII="1"):
        check("ASCII 模式给备选", U.glyph("rail") == U.GLYPHS["rail"][1])
        check("ASCII 字形全为可打印 ASCII",
              all(1 <= ord(c) < 128 for _, pair in U.GLYPHS.items()
                  for c in pair[1]))
        check("unicode_ok=False", U.unicode_ok() is False)
    with env(XLLY_CLI_ASCII=None):
        check("未知字形原样返回", U.glyph("no-such") == "no-such")
    check("字形数量 >= 25", len(U.GLYPHS) >= 25, str(len(U.GLYPHS)))


def t4():
    print("T4 宽度 / 截断 / 折行：不超宽、不丢字符、ANSI 安全")
    check("body_avail 扣掉轨道", U.body_avail(80) == 80 - U.RAIL_W)
    check("core_avail 再扣缩进", U.core_avail(80) == 80 - U.RAIL_W - U.INDENT)
    check("body_avail 有下限", U.body_avail(10) >= 12)
    check("num_width 随行数变宽", U.num_width(9) == 2
          and U.num_width(99) == 2 and U.num_width(100) == 3
          and U.num_width(9999) == 4 and U.num_width(100000) == 4)
    check("CJK 宽度=2", U.dw("汉") == 2 and U.dw("a") == 1)

    samples = ["abcdefghij", "中文混排 abc 测试内容", "路径/xlly_harness/cli/ui_spec.py"]
    ok_w = ok_plain = True
    for s in samples:
        for w in range(1, 13):
            t = U.trunc(s, w)
            if U.dw(t) > w:
                ok_w = False
                print("    溢出 w=%d %r -> %r" % (w, s, t))
            if ANSI_RE.search(t):
                ok_plain = False
    check("trunc 任意宽度不超宽", ok_w)
    check("trunc 不向纯文本注入 ANSI", ok_plain)
    check("trunc 放得下时原样返回", U.trunc("abc", 10) == "abc")

    with env(XLLY_CLI_COLOR="truecolor"):
        colored = U.style("abcdefghij", "text")
        for w in (2, 5, 9):
            t = U.trunc(colored, w)
            check("ANSI 截断复位 w=%d" % w,
                  U.dw(t) <= w and t.endswith("\033[0m"), repr(t))
        long_colored = U.style("abcdefghij", "text", bold=True)
        segs = U.split_visible(long_colored, 4)
        check("split 每段不超宽",
              all(U.dw(s) <= 4 for s in segs), repr(segs))
        check("split 去 ANSI 后拼接等于原文",
              U.plain("".join(segs)) == "abcdefghij",
              repr([U.plain(s) for s in segs]))
        check("split 每段都复位", all(s.endswith("\033[0m") for s in segs))
    plain_segs = U.split_visible("中文测试abcdef", 3)
    check("split 纯文本也安全",
          all(U.dw(s) <= 3 for s in plain_segs)
          and "".join(plain_segs) == "中文测试abcdef")
    check("min 宽度至少吃一个字符", len(U.split_visible("汉", 1)) == 1)


def t5():
    print("T5 ANSI/OSC 剥离：plain() 拿到纯文本")
    text = "a" + U.fg("text") + "b\033[0m" + "\x1b]8;;https://x.y\x1b\\L\x1b]8;;\x1b\\c"
    got = U.plain(text)
    check("CSI 与 OSC 都被剥掉", got == "abLc", repr(got))
    check("tokens 不丢可见字符",
          "".join(t for esc, t in U.tokens(text) if not esc) == got)
    check("plain(None) 安全", U.plain(None) == "")
    check("plain 无 ESC 时原样", U.plain("中文") == "中文")


def t6():
    print("T6 超链接：支持 OSC8 时生成可点击序列，否则给可读降级")
    with env(XLLY_CLI_COLOR="truecolor", COLORTERM="truecolor"), tty(True):
        s = U.hyperlink("https://x.y/z", "打开")
        check("OSC8 可用时带 ]8;;", "\x1b]8;;" in s, repr(s))
        check("OSC8 去控制序列后文本完整", U.plain(s) == "打开", repr(U.plain(s)))
        check("osc8_ok=True", U.osc8_ok() is True)
    with env(XLLY_CLI_COLOR="truecolor"), tty(False):
        s = U.hyperlink("https://x.y/z", "打开")
        check("非 TTY 不用 OSC8", "\x1b]8;;" not in s and "打开" in s
              and "https://x.y/z" in s, repr(s))
        check("osc8_ok=False", U.osc8_ok() is False)
    with env(XLLY_CLI_COLOR="never"), tty(True):
        s = U.hyperlink("https://x.y/z", "打开")
        check("无色档不用 OSC8", "\x1b" not in s, repr(s))


def t7():
    print("T7 describe()：给文档/状态页的事实结构")
    d = U.describe()
    check("版本字段", d.get("spec_version") == U.SPEC_VERSION)
    check("角色字段与 ROLES 对齐", set(d["roles"]) == set(U.ROLES))
    check("字形字段与 GLYPHS 对齐", set(d["glyphs"]) == set(U.GLYPHS))
    check("角色含 hex 可用信息", all(len(v["rgb"]) == 3 for v in d["roles"].values()))


# ── T8 独立换算：256 色号 → RGB → WCAG 对比度（不复用被测实现）────────
_XTERM16 = (
    (0, 0, 0), (128, 0, 0), (0, 128, 0), (128, 128, 0),
    (0, 0, 128), (128, 0, 128), (0, 128, 128), (192, 192, 192),
    (128, 128, 128), (255, 0, 0), (0, 255, 0), (255, 255, 0),
    (0, 0, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255),
)


def _xterm_rgb(n):
    n = int(n)
    if 0 <= n < 16:
        return _XTERM16[n]
    if n < 232:
        n -= 16
        return tuple(0 if v == 0 else 55 + v * 40
                     for v in (n // 36, (n % 36) // 6, n % 6))
    v = 8 + (n - 232) * 10
    return (v, v, v)


def _rgb_lum(c):
    def ch(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(x) for x in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _rgb_contrast(a, b):
    la, lb = _rgb_lum(a), _rgb_lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


#: 承载正文的层级底；block.*/flash/hover 是色块自底或瞬时反馈，只进全矩阵报告。
_SUBSTRATE = ("canvas", "sunken", "surface", "elevated", "popup", "sel")
#: 结构性前景（分割线/框线/行号分隔），低对比是设计如此，不套正文门槛。
_STRUCTURAL_FG = {"hud.line", "table.border", "code.sep"}
#: 实底胶囊专用前景：按语义只出现在 `sel.solid` 实心底上（胶囊没有未选中
#: 对照，渲染层也只有 `esc_chip` / `_paint_copy_pill` 两个调用点），因此
#: 不存在「该前景压层级底/块底」的用法，不参与通用的「任意前景×任意底」矩阵。
#: 它与 `sel.solid` 的对比度由下面的定向断言和
#: `tests/tui_solid_capsule_test.py` 钉住。**若将来有人把它用到别的底上，
#: 这个豁免就是错的**——新增调用点时必须先删掉这里、再补对应底色断言。
_SOLID_ONLY_FG = {"sel.solid.text"}
#: M20 之前就存在的同 RGB 组合，属独立缺陷；每次运行都打印，禁止新增。
_KNOWN_SAME_RGB = {("code.sep", "block.flash")}


def _code256(role, bg=False):
    p = U.color_params(role, "256", bg=bg)
    return int(p[2]) if p and len(p) == 3 and p[1] == "5" else None


def t8():
    print("T8 256 档语义色可辨性（M20：surface 不得与 canvas 同码）")
    prev = U.theme_name()
    try:
        for theme in ("dark", "light"):
            U.set_theme(theme)
            canvas = _code256("canvas", True)
            surface = _code256("surface", True)
            crgb, srgb = _xterm_rgb(canvas), _xterm_rgb(surface)
            dist = sum((a - b) ** 2 for a, b in zip(crgb, srgb)) ** 0.5
            check("%s/surface 256 与 canvas 不同码" % theme,
                  surface != canvas, str((surface, canvas)))
            check("%s/surface 与 canvas RGB 距离 ≥ 32" % theme,
                  dist >= 32, str(round(dist, 1)))
            used = {_code256(r) for r in U.ROLES}
            used |= {_code256(b, True) for b in U.BG_ROLES if b != "surface"}
            check("%s/surface 的 256 码未被其他语义角色占用" % theme,
                  surface not in used, str(surface))

            fgs = {r: _code256(r) for r in U.ROLES
                   if _code256(r) is not None and r not in _SOLID_ONLY_FG}
            bgs = {b: _code256(b, True) for b in U.BG_ROLES
                   if _code256(b, True) is not None}
            eq = sorted((r, b) for r in fgs for b in bgs if fgs[r] == bgs[b])
            new = [x for x in eq if x not in _KNOWN_SAME_RGB]
            check("%s 无新增同 RGB 前景×背景组合" % theme, not new, str(new[:8]))
            for pair in eq:
                if pair in _KNOWN_SAME_RGB:
                    print("    [记录] %s/%s 同 RGB（M20 之外，已记录，"
                          "不属本轮范围）" % pair)

            bad = []
            for r in fgs:
                if r in _STRUCTURAL_FG:
                    continue
                for b in _SUBSTRATE:
                    c = _rgb_contrast(_xterm_rgb(fgs[r]), _xterm_rgb(bgs[b]))
                    if c < 1.2:
                        bad.append((r, b, round(c, 3)))
            check("%s 正文前景对层级底对比度 ≥ 1.2" % theme, not bad,
                  str(bad[:8]))

            # 实底胶囊的唯一定向组合：深字压 sel.solid，256 档仍须可读。
            for r in sorted(_SOLID_ONLY_FG):
                c = _rgb_contrast(_xterm_rgb(_code256(r)),
                                  _xterm_rgb(_code256("sel.solid", True)))
                check("%s/%s 压 sel.solid 对比度 ≥ 4.5" % (theme, r),
                      c >= 4.5, "%.2f:1" % c)

            low = [(r, b, round(_rgb_contrast(_xterm_rgb(fgs[r]),
                                             _xterm_rgb(bgs[b])), 3))
                   for r in fgs for b in bgs
                   if _rgb_contrast(_xterm_rgb(fgs[r]),
                                    _xterm_rgb(bgs[b])) < 3.0]
            print("    [报告] %s 前景×背景 <3:1 共 %d / %d 对；示例 %s"
                  % (theme, len(low), len(fgs) * len(bgs), low[:5]))

            for b in U.BG_ROLES:
                if U.color_params(b, "none", bg=True) != []:
                    check("%s/%s 无色档不新增 SGR" % (theme, b), False, b)
            check("%s 无色档全部背景语义色不新增 SGR" % theme, True)
    finally:
        U.set_theme(prev)


if __name__ == "__main__":
    for fn in (t1, t2, t3, t4, t5, t6, t7, t8):
        fn()
        print()
    print("=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过：颜色档位 / 调色板 / 字形 / 宽度 / 降级都符合规范")