"""色块单测：颜色闭合 + 不溢出。

[2026-10-01] 上一轮人家说「CSS 改动单测证明不了」，那是错的。
溢出的根因有两种，都在代码里，都能测：
  a) 开色码多于 \\033[0m（没闭合）-> 颜色漏到后续内容，看起来"吞掉下一行"
  b) padding 算出负数，' ' * -3 变成 0 -> 右边框塌掉
本文件同时断言这两条。

注意：非 TTY 下 rich 会关掉颜色（open=0），那样测了个寂寞。
所以这里先强制打开颜色再跑。

运行：cd ~/xlly-harness && python tests/color_block_test.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness import ui as UI
from xlly_harness.cli import rich as R

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
OPEN = re.compile(r"\x1b\[(?![0m])[0-9;]*m")

FAILS = []


def force_color():
    """把颜色强制打开，否则测不到闭合问题。"""
    # [2026-10-09 修] 只改 UI.C 与 rich._COLOR_OK 不够：rich_advanced 的
    # _RST 走 cli.color 的开关，那边没打开时重置序列返回空串，而上面的
    # C.DIM / C.BOLD 已被改成真码，于是「有开无闭」（icon_list 开 2 闭 0）。
    # cli.color.enabled() 每次都读环境变量，所以在这里设就行。
    os.environ["XLLY_FORCE_COLOR"] = "1"
    for name, code in [("RESET", "\033[0m"), ("BOLD", "\033[1m"),
                       ("DIM", "\033[2m"), ("WHITE", "\033[97m"),
                       ("GREY", "\033[90m"), ("RED", "\033[91m"),
                       ("GREEN", "\033[92m"), ("YELLOW", "\033[93m"),
                       ("BLUE", "\033[94m"), ("MAGENTA", "\033[95m"),
                       ("CYAN", "\033[96m")]:
        if hasattr(UI.C, name):
            setattr(UI.C, name, code)
    R._COLOR_OK = True


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


CASES = [
    ("banner", {"type": "banner", "text": "折行已定稿", "subtitle": "段内不换行", "color": "ok"}),
    ("badges", {"type": "badges", "items": [{"text": "已通过", "color": "ok"},
                                           {"text": "待测", "color": "warn"},
                                           {"text": "已废除", "color": "error"}]}),
    ("callout-ok", {"type": "callout", "kind": "ok", "title": "成功",
                    "text": "全部单测通过，这句故意写长一点好触发折行。"}),
    ("callout-err", {"type": "callout", "kind": "error", "title": "错误",
                     "text": "颜色没闭合就会漏到后面。"}),
    ("section", {"type": "section", "title": "表格对齐修复", "subtitle": "md_fix"}),
    # [2026-10-16 补] 渐变标题：与 section 同一种病（每字符一个色码 + 末尾一个 reset），
    # 此前没进用例，所以它的 100+ 开 / 3 闭一直没被测到。
    ("title", {"type": "title", "text": "颜色闭合", "cmap": "rainbow"}),
    ("success", {"type": "success", "text": "成功提示"}),
    ("warn", {"type": "warn", "text": "警告提示"}),
    ("error", {"type": "error", "text": "错误提示"}),
    ("card", {"type": "card", "title": "卡片", "body": "正文", "footer": "脚注"}),
    ("box", {"type": "box", "title": "盒子", "lines": ["第一行", "第二行"]}),
    ("icon_list", {"type": "icon_list", "items": [{"text": "折行", "status": "ok", "hint": "已定稿"},
                                                  {"text": "表格", "status": "warn", "hint": "修好"}]}),
]


def main():
    force_color()
    W = R._term_width()
    print("终端宽度 = %d，块数 = %d" % (W, len(CASES)))
    print()
    for name, blk in CASES:
        out = R.render_block(blk) or ""
        plain = ANSI.sub("", out)
        n_open = len(OPEN.findall(out))
        n_reset = out.count("\033[0m")
        widths = [R._dw(l) for l in plain.split("\n")] or [0]
        widest = max(widths)
        print("%-12s 开色=%-3d 闭色=%-3d 最宽=%-3d" % (name, n_open, n_reset, widest))
        check("%s 颜色闭合（闭 >= 开）" % name, n_reset >= n_open,
              "开 %d 闭 %d" % (n_open, n_reset))
        check("%s 不超终端宽度" % name, widest <= W, "最宽 %d > %d" % (widest, W))
        check("%s 有内容" % name, bool(plain.strip()))
        if name in ("section", "title"):
            # [2026-10-16 新增] 渐变量化的护栏：按段上色后开色数是「段数」级别
            # （每侧 6 段 + 标题色），不是「字符数」级别。修之前实测 section = 103。
            # 上限给 24 留了余量（窄终端的段数只会更少，不会更多）。
            check("%s 转义已按段量化（开色 <= 24）" % name, n_open <= 24,
                  "开 %d" % n_open)
        if name in ("badges", "card", "box", "icon_list"):
            check("%s 末行不是纯空格" % name, plain.rstrip().split("\n")[-1].strip() != "",
                  repr(plain[-12:]))


def t_bigtext():
    """[2026-10-16 新增] banner 要用**5 行大字母**（用户口径：和 XLLY 标题一样）。

    由来：用户看到 `自评 6.5 / 10` 那个框里只有一行小字，要求改成艺术字。
    这里钉住四件事：
      ① 分数这种短文本画成大字（行数明显多于单行的 5 行）；
      ② **所有行的显示宽度必须一致** —— 实测踩过一次：`render_art` 会 rstrip，
         按首行宽度算内边距会让某一行的右边框飞出去（截图可见）；
      ③ 中文映射不到时**原样显示在中间行**（不丢字、不猜笔画）；
      ④ 超宽 / `big=False` 老实退回单行。
    """
    print("\n[大字横幅]")
    W = R._term_width()
    art = R.render_block({"type": "banner", "text": "6.5/10"}) or ""
    rows = ANSI.sub("", art).split("\n")
    check("分数画成大字（行数 > 单行的 5）", len(rows) > 5, str(len(rows)))
    ws = [R._dw(r) for r in rows]
    check("所有行显示宽度一致（右边框不许歪）", len(set(ws)) == 1, str(ws))
    check("确实是「画」出来的（含竖线/斜线笔画，不只是原字符）",
          any(ch in ANSI.sub("", art) for ch in ("|", "/", "\\", "-")), "")

    mix = R.render_block({"type": "banner", "text": "自评 6.5/10"}) or ""
    check("中文不丢字（中间行原样显示）", "自" in mix and "评" in mix)
    check("混排也不超终端宽度", max(R._dw(r) for r in ANSI.sub("", mix).split("\n")) <= W)

    long_txt = "很长的说明" * 40
    long = R.render_block({"type": "banner", "text": long_txt}) or ""
    _plain_long = ANSI.sub("", long)
    check("超宽时**不**画大字（退回普通排版）", "\\_/" not in _plain_long and "|_|" not in _plain_long,
          _plain_long.strip()[:40])
    from xlly_harness.cli import bigtext as _BT
    check("bigtext.fits 对超长文本如实返回 False", _BT.fits(long_txt, W - 8) is False,
          str(_BT.art_width(long_txt)))
    off = R.render_block({"type": "banner", "text": "6.5/10", "big": False}) or ""
    _n2 = len(ANSI.sub("", off).split("\n"))
    check("big=False 时保持单行", _n2 == 5, str(_n2))


if __name__ == "__main__":
    main()
    t_bigtext()
    print()
    print("=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过")
