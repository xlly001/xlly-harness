# -*- coding: utf-8 -*-
"""cli/gfx 包测试：能力探测 / 半块渲染 / SVG 光栅化 / HTML 抽取。

四组判定对应四层降级：
  1. 能力探测的四种判定与证据（纯函数，喂字典，不读真实终端）；
  2. 半块渲染的字符数 / 宽度一致性（宽度走 cli.widths 同一口径）；
  3. SVG 子集光栅化的几何正确性（简单图形做像素断言）+ 未支持元素清单非空；
  4. HTML 抽取 SVG / img 与文本摘要降级。

另有四条补充：
  5. 逐字形可编码探测（utf-8 / gb18030 / cp437 通过，cp936 缺 ▀、cp1252 全缺，
     降级理由点名字形与编码）；闸门只收真正会输出的 4 个字形，框线字符不进闸门；
  6. 降级提示（i18n key + 编码名 + 缺失字形，同一编码只提示一次）；
  7. 可编码 ≠ 排版安全：``width_ambiguous`` 的 14 个字形逐个实测 EAW=A；
  8. 真实 SVG 样本（仓库内自带的 ``tests/fixtures/svg/favicon.svg``，不跨产品读文件）。

不写盘、不联网、不依赖任何第三方。
"""
import base64
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT                            # noqa: E402

from xlly_harness.cli import widths as W               # noqa: E402
from xlly_harness.cli.gfx import (                     # noqa: E402
    ENCODING_HINT_KEY, Bitmap, Level, SvgError, degradation_hint, detect,
    describe_tiers, extract, hint_once, rasterize, render, render_blocks,
    render_html, render_svg,
)

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("  [ok] " + name)
    else:
        print("  [!!] " + name + (("  ← " + str(detail)) if detail else ""))
        FAILS.append(name)


def _widths_ok(lines, widths):
    return len(lines) == len(widths) and all(
        W.dw(line) == w for line, w in zip(lines, widths))


def _plain(line):
    return W.plain(line)


# ═══════════════════════════════════════════════════════
# 1. 能力探测
# ═══════════════════════════════════════════════════════

def test_capability():
    print("\n[1] 能力探测（纯函数 / 证据可回查）")
    c = detect({"KITTY_WINDOW_ID": "1"})
    check("KITTY_WINDOW_ID -> kitty", c.level == Level.KITTY, c)
    check("kitty 证据可回查", any("KITTY_WINDOW_ID" in e for e in c.evidence), c.evidence)

    c = detect({"TERM": "xterm-kitty"})
    check("TERM 含 kitty -> kitty", c.level == Level.KITTY, c)
    check("kitty 协议名", c.protocol == "kitty", c.protocol)
    check("协议级终端视为真彩", c.ansi_color is True, c)

    c = detect({"TERM_PROGRAM": "iTerm.app"})
    check("TERM_PROGRAM=iTerm.app -> iterm2", c.level == Level.ITERM2, c)

    c = detect({"TERM": "xterm-256color", "COLORTERM": "truecolor"})
    check("COLORTERM=truecolor -> truecolor", c.level == Level.TRUECOLOR, c)
    check("truecolor 出 ANSI", c.ansi_color is True, c)
    check("truecolor 协议名", c.protocol == "ansi24", c.protocol)

    c = detect({"TERM": "xterm-sixel"})
    check("TERM 含 sixel -> sixel", c.level == Level.SIXEL, c)

    c = detect({}, da1="\x1b[?62;4;6c")
    check("DA1 属性 4 -> sixel", c.level == Level.SIXEL, c)
    check("DA1 证据可回查", any("da1" in e for e in c.evidence), c.evidence)

    c = detect({})
    check("空环境 -> plain", c.level == Level.PLAIN, c)
    check("空环境不出 ANSI", c.ansi_color is False, c)

    c = detect({"TERM": "dumb", "COLORTERM": "truecolor"})
    check("TERM=dumb 直接降为 plain", c.level == Level.PLAIN, c)
    check("TERM=dumb 不发 ANSI", c.ansi_color is False, c)

    c = detect({"COLORTERM": "truecolor", "NO_COLOR": "1"})
    check("NO_COLOR 强制单色", c.ansi_color is False, c)
    check("NO_COLOR 仍保留能力等级", c.level == Level.TRUECOLOR, c)

    c = detect({"LANG": "C", "LC_ALL": "C"})
    check("非 UTF-8 -> 半块不可用", c.unicode_blocks is False, c)
    c = detect({"LANG": "zh_CN.UTF-8"})
    check("UTF-8 -> 半块可用", c.unicode_blocks is True, c)

    # 逐字形可编码探测：判定只看「这些字形在该编码下能不能落地」。
    # 实测 cp936 缺 ▀(U+2580)——GB2312 只收了 ▄/█ 与框线，没收上半块。
    from xlly_harness.cli.gfx.capability import REQUIRED_GLYPHS
    check("字形集包含 ▀▄█", all(g in REQUIRED_GLYPHS for g in "▀▄█"),
          REQUIRED_GLYPHS)
    c = detect({"LANG": "zh_CN.gb18030"})
    check("gb18030 全部字形可编码 -> 半块可用", c.unicode_blocks is True,
          c.evidence)
    c = detect({}, encoding="cp437")
    check("cp437 全部字形可编码 -> 半块可用", c.unicode_blocks is True,
          c.evidence)
    c = detect({"LANG": "zh_CN.cp936"})
    check("cp936 缺 ▀ -> 半块不可用", c.unicode_blocks is False, c.evidence)
    check("cp936 降级理由点名 ▀ 与 cp936",
          any("▀" in e and "cp936" in e for e in c.evidence), c.evidence)
    c = detect({"PYTHONIOENCODING": "cp1252"})
    check("cp1252 缺字形 -> 半块不可用", c.unicode_blocks is False, c.evidence)
    check("cp1252 降级理由点名字形与编码",
          any("▀" in e and "cp1252" in e for e in c.evidence), c.evidence)
    c = detect({"PYTHONIOENCODING": "utf-8:surrogateescape"})
    check("PYTHONIOENCODING 去掉 :errors", c.unicode_blocks is True, c.evidence)
    c = detect({"LANG": "zh_CN.cp936"}, encoding="gb18030")
    check("显式 encoding 优先于环境变量", c.unicode_blocks is True, c.evidence)
    c = detect({}, encoding="cp1252")
    check("显式 encoding 单独生效", c.unicode_blocks is False, c.evidence)
    c = detect({}, encoding="no-such-codec")
    check("未知编码 -> 半块不可用", c.unicode_blocks is False, c.evidence)
    c = detect({"LANG": "en_US"})
    check("locale 未写编码时不作为证据", c.unicode_blocks is True, c.evidence)

    # 闸门只收「真正会输出」的字形；框线字符不进闸门（否则是误降级）。
    import unicodedata
    from xlly_harness.cli.gfx.capability import (BOX_GLYPHS,
                                                 WIDTH_AMBIGUOUS_GLYPHS)
    check("闸门字形恰为 4 个（▀▄█ + 空格）", len(REQUIRED_GLYPHS) == 4,
          REQUIRED_GLYPHS)
    check("闸门不含框线字符", not (set(BOX_GLYPHS) & set(REQUIRED_GLYPHS)),
          REQUIRED_GLYPHS)
    check("width_ambiguous 覆盖框线字符",
          set(BOX_GLYPHS) <= set(c.width_ambiguous), c.width_ambiguous)
    check("width_ambiguous 也覆盖块字符（它们同样是 A 类）",
          all(g in c.width_ambiguous for g in "▀▄█"), c.width_ambiguous)
    amb = [g for g in WIDTH_AMBIGUOUS_GLYPHS
           if unicodedata.east_asian_width(g) == "A"]
    check("width_ambiguous 全部实测 EAW=A",
          len(amb) == len(WIDTH_AMBIGUOUS_GLYPHS), WIDTH_AMBIGUOUS_GLYPHS)
    check("evidence 注明「可编码 ≠ 排版安全」",
          any("EAW=A" in e and "2 列" in e for e in c.evidence), c.evidence)

    # 降级提示：只报「编不出来」的那个字形与编码，且同一编码只报一次。
    c = detect({"LANG": "zh_CN.cp936"})
    h = degradation_hint(c)
    check("降级给出提示 key", h is not None and h[0] == ENCODING_HINT_KEY, h)
    check("提示参数带编码名", h is not None and h[1]["encoding"] == "cp936", h)
    check("提示参数带缺失字形", h is not None and "▀" in h[1]["glyphs"], h)
    check("可编码时没有提示", degradation_hint(detect({})) is None,
          degradation_hint(detect({})))
    seen = set()
    check("同一编码只提示一次", hint_once(h, seen) is not None
          and hint_once(h, seen) is None, seen)
    h2 = degradation_hint(detect({}, encoding="cp1252"))
    check("换编码仍是新提示", hint_once(h2, seen) is not None, seen)

    # 纯函数：注入字典优先于真实环境
    old = os.environ.get("KITTY_WINDOW_ID")
    os.environ["KITTY_WINDOW_ID"] = "999"
    try:
        c = detect({})
        check("feed {} 不读真实环境", c.level == Level.PLAIN, c)
    finally:
        if old is None:
            os.environ.pop("KITTY_WINDOW_ID", None)
        else:
            os.environ["KITTY_WINDOW_ID"] = old

    env = {"TERM": "xterm-kitty"}
    before = dict(env)
    detect(env)
    check("探测不修改入参", env == before, env)

    text = describe_tiers()
    check("分级表覆盖 5 级", all(k in text for k in
                              ("kitty", "iterm2", "sixel", "truecolor", "plain")),
          text)


# ═══════════════════════════════════════════════════════
# 2. 半块渲染
# ═══════════════════════════════════════════════════════

def test_blocks():
    print("\n[2] 半块渲染（两像素行 -> 一字符行）")
    red, blue, green = (255, 0, 0), (0, 0, 255), (0, 255, 0)

    frame = render_blocks(Bitmap.from_rows([[red, blue]]))
    check("1 像素行 -> 1 字符行", len(frame.lines) == 1, len(frame.lines))
    check("横向像素数 == 字符宽度", frame.widths == (2,), frame.widths)
    check("单行上下透明 -> ▀▀", _plain(frame.lines[0]) == "▀▀", repr(frame.lines[0]))
    check("彩色行含 ANSI", "\x1b[38;2;" in frame.lines[0], repr(frame.lines[0]))

    frame = render_blocks(Bitmap.from_rows([[red], [blue]]))
    check("两像素行 -> 一个字符", _plain(frame.lines[0]) == "▀", repr(frame.lines[0]))
    check("上下异色带背景色", "\x1b[48;2;" in frame.lines[0], repr(frame.lines[0]))
    check("单列宽度为 1", frame.widths == (1,), frame.widths)

    frame = render_blocks(Bitmap.from_rows([[red], [red]]))
    check("上下同色 -> █", _plain(frame.lines[0]) == "█", repr(frame.lines[0]))
    check("上下同色不带背景色", "\x1b[48;2;" not in frame.lines[0], repr(frame.lines[0]))

    frame = render_blocks(Bitmap.from_rows([[None], [None]]))
    check("全透明 -> 空格", _plain(frame.lines[0]) == " ", repr(frame.lines[0]))

    frame = render_blocks(Bitmap.from_rows([[red], [blue], [green]]))
    check("奇数像素行向上取整", len(frame.lines) == 2, len(frame.lines))
    check("最后一行只画上半块", _plain(frame.lines[1]) == "▀", repr(frame.lines[1]))

    frame = render_blocks(Bitmap.from_rows([[red, blue, green]]), color=False)
    check("无彩色模式不出 ANSI", "\x1b[" not in frame.lines[0], repr(frame.lines[0]))
    check("无彩色仍是半块剪影", _plain(frame.lines[0]) == "▀▀▀", repr(frame.lines[0]))

    bmp = Bitmap.from_rows([[red] * 5, [blue] * 5])
    frame = render_blocks(bmp, max_columns=3)
    check("max_columns 裁切到 3 列", frame.widths == (3,), frame.widths)
    check("裁切后字符数一致", len(_plain(frame.lines[0])) == 3, repr(frame.lines[0]))

    bmp = Bitmap.from_rows([[red, red], [None, blue]])
    frame = render_blocks(bmp)
    check("逐行宽度与 dw 一致", _widths_ok(frame.lines, frame.widths), frame.widths)

    from xlly_harness.cli.gfx import blocks
    desc = blocks.describe(Bitmap.from_rows([[red, red], [None, blue]]))
    check("文本摘要含像素尺寸", any("像素" in x for x in desc), desc)
    check("文本摘要含主色", any("主色" in x for x in desc), desc)

    small = blocks.fit(Bitmap.from_rows([[red] * 4 for _ in range(4)]), 2, rows=1)
    check("fit 缩到 2x2 像素", (small.width, small.height) == (2, 2),
          (small.width, small.height))


# ═══════════════════════════════════════════════════════
# 3. SVG 光栅化
# ═══════════════════════════════════════════════════════

def _svg(body, vb="0 0 10 10"):
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="%s">%s</svg>' % (vb, body)


def test_svg():
    print("\n[3] SVG 子集光栅化（像素断言）")
    red = (255, 0, 0)
    res = rasterize(_svg('<rect width="5" height="10" fill="red"/>'),
                    width=10, height=10)
    check("rect 左半像素命中", res.bitmap.at(1, 5) == red, res.bitmap.at(1, 5))
    check("rect 右半像素透明", res.bitmap.at(8, 5) is None, res.bitmap.at(8, 5))
    check("rect 不产生未渲染清单", res.unsupported == (), res.unsupported)

    res = rasterize(_svg('<circle cx="5" cy="5" r="3" fill="#0000ff"/>'),
                    width=10, height=10)
    check("circle 圆心命中", res.bitmap.at(5, 5) == (0, 0, 255), res.bitmap.at(5, 5))
    check("circle 角落不命中", res.bitmap.at(0, 0) is None, res.bitmap.at(0, 0))

    res = rasterize(_svg('<line x1="0" y1="5" x2="10" y2="5" '
                         'stroke="black" stroke-width="2"/>'),
                    width=10, height=10)
    row_hit = any(res.bitmap.at(x, 5) is not None for x in range(10))
    check("line 描边命中中线", row_hit, res.bitmap.rows[5])
    check("line 不影响顶行", all(p is None for p in res.bitmap.rows[0]),
          res.bitmap.rows[0])

    res = rasterize(_svg('<polygon points="0,0 10,0 0,10" fill="green"/>'),
                    width=10, height=10)
    check("polygon 内部命中", res.bitmap.at(1, 1) == (0, 128, 0), res.bitmap.at(1, 1))
    check("polygon 外部不命中", res.bitmap.at(8, 8) is None, res.bitmap.at(8, 8))

    res = rasterize(_svg('<path d="M0,0 L10,0 L0,10 Z" fill="purple"/>'),
                    width=10, height=10)
    check("path 三角形内部命中", res.bitmap.at(1, 1) == (128, 0, 128),
          res.bitmap.at(1, 1))
    check("path 三角形外部不命中", res.bitmap.at(8, 8) is None, res.bitmap.at(8, 8))

    res = rasterize(_svg('<rect width="10" height="10" fill="red"/>'
                         '<path d="M0 0 C 5 0 10 5 10 10 L0 10 Z" fill="blue"/>'),
                    width=10, height=10)
    check("C 曲线路径可光栅化", res.bitmap.visible() > 50, res.bitmap.visible())

    res = rasterize(_svg('<text x="1" y="5">hi</text>'
                         '<rect width="5" height="10" fill="red"/>'),
                    width=10, height=10)
    joined = " | ".join(res.unsupported)
    check("text 进未渲染清单", "text" in joined, res.unsupported)
    check("不支持元素不影响其它元素", res.bitmap.at(1, 5) == red, res.bitmap.at(1, 5))

    res = rasterize(_svg('<path d="M0 0 A5 5 0 0 1 10 10"/>'), width=10, height=10)
    joined = " | ".join(res.unsupported)
    check("未支持命令 A 进清单", "path" in joined and "A" in joined, res.unsupported)
    check("整条 path 不绘制", res.bitmap.visible() == 0, res.bitmap.visible())

    res = rasterize(_svg('<rect width="10" height="10" fill="red" '
                         'transform="translate(1,1)"/>'), width=10, height=10)
    joined = " | ".join(res.unsupported)
    check("transform 进清单", "transform" in joined, res.unsupported)
    check("带 transform 的元素不硬画", res.bitmap.visible() == 0, res.bitmap.visible())

    res = rasterize(_svg('<rect width="5" height="10" fill="chartreuse9"/>'),
                    width=10, height=10)
    check("未知颜色给 warning", any("未知颜色" in w for w in res.warnings),
          res.warnings)
    check("未知颜色退回黑色", res.bitmap.at(1, 5) == (0, 0, 0), res.bitmap.at(1, 5))

    res = rasterize(_svg('<rect width="5" height="10" fill="red"/>'),
                    width=10, height=10, background=(10, 20, 30))
    check("background 填充透明像素", res.bitmap.at(8, 5) == (10, 20, 30),
          res.bitmap.at(8, 5))

    res = rasterize(_svg('<rect width="50%" height="10" fill="red"/>'),
                    width=10, height=10)
    check("百分比尺寸不当用户单位硬读", res.bitmap.visible() == 0,
          res.bitmap.visible())
    check("百分比尺寸给 warning", any("宽高非正" in w for w in res.warnings),
          res.warnings)

    out = render_svg(_svg('<rect width="10" height="10" fill="red"/>'), columns=10)
    check("render_svg 字符行 = 像素行/2", out.char_rows == 5, out.char_rows)
    check("render_svg 宽度一致", out.widths == (10,) * 5, out.widths)
    check("render_svg 每行字符数一致", all(len(_plain(l)) == 10 for l in out.lines),
          [_plain(l) for l in out.lines])

    try:
        rasterize("<svg><rect></svg>")
        check("坏 XML 抛 SvgError", False)
    except SvgError:
        check("坏 XML 抛 SvgError", True)
    try:
        rasterize("<html/>")
        check("非 svg 根抛 SvgError", False)
    except SvgError:
        check("非 svg 根抛 SvgError", True)


# ═══════════════════════════════════════════════════════
# 4. HTML 抽取与降级
# ═══════════════════════════════════════════════════════

def test_html():
    print("\n[4] HTML 抽取（svg / img / 文本摘要）")
    svg = _svg('<rect width="5" height="10" fill="red"/>')
    html = ('<html><body><h1>标题</h1><p>正文段落</p>'
            '<ul><li>条目一</li></ul>' + svg +
            '<img alt="远端" src="https://example.com/a.png"></body></html>')
    ex = extract(html)
    check("抽出 1 个内联 SVG", len(ex.svgs) == 1, len(ex.svgs))
    check("摘要含标题", any("标题" in l for l in ex.summary_lines), ex.summary_lines)
    check("摘要含正文", any("正文段落" in l for l in ex.summary_lines), ex.summary_lines)
    check("摘要含列表标记", any(l.startswith("- ") for l in ex.summary_lines),
          ex.summary_lines)
    check("远程 img 进未渲染清单", any("img" in u for u in ex.unsupported),
          ex.unsupported)
    check("img 登记为 remote", len(ex.images) == 1 and ex.images[0].kind == "remote",
          ex.images)

    b64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    ex = extract('<img alt="svg图" src="data:image/svg+xml;base64,%s">' % b64)
    check("data:svg 抽出 1 个 SVG", len(ex.svgs) == 1, len(ex.svgs))
    check("data:svg 登记 kind", ex.images and ex.images[0].kind == "data-svg",
          ex.images)

    ex = extract('<img src="data:image/png;base64,iVBORw0KGgo=">')
    check("data:png 进未渲染清单",
          any("image/png" in u for u in ex.unsupported), ex.unsupported)
    check("data:png 不产出 SVG", ex.svgs == (), ex.svgs)

    ex = extract('<svg viewBox="0 0 10 10"><rect width="5" height="10"/>')
    check("未闭合 svg 仍尽力渲染", len(ex.svgs) == 1, len(ex.svgs))
    check("未闭合 svg 如实登记", any("未闭合" in u for u in ex.unsupported),
          ex.unsupported)

    out = render_html(html, columns=20)
    check("render_html 有图形标题", any("[图形 1]" in l for l in out.lines), out.lines)
    check("render_html 图形计数", out.graphics == 1, out.graphics)
    check("render_html 宽度一致", _widths_ok(out.lines, out.widths), out.widths)
    check("render_html 无超宽行", all(w <= 20 for w in out.widths), out.widths)

    out = render_html(html, columns=20, text_fallback=True)
    check("文本降级带像素摘要", any("像素" in l for l in out.lines), out.lines)


# ═══════════════════════════════════════════════════════
# 5. 统一入口
# ═══════════════════════════════════════════════════════

def test_render():
    print("\n[5] 统一入口按能力分级")
    svg = _svg('<rect width="10" height="10" fill="red"/>')
    out = render(svg, columns=10, env={"COLORTERM": "truecolor"})
    check("auto 识别 svg", out.kind == "svg", out.kind)
    check("truecolor 等级", out.level == Level.TRUECOLOR, out.level)
    check("truecolor 出 ANSI", "\x1b[38;2;" in out.lines[0], repr(out.lines[0]))
    check("render 宽度一致", _widths_ok(out.lines, out.widths), out.widths)

    out = render(svg, columns=10, env={"LANG": "C", "LC_ALL": "C"})
    check("非 UTF-8 降级文本摘要", any("像素" in l for l in out.lines), out.lines)
    check("降级不出半块字符", all("█" not in l for l in out.lines), out.lines)
    check("降级结果带用户可见提示", out.hint is not None
          and out.hint[0] == ENCODING_HINT_KEY, out.hint)

    out = render(svg, columns=10, env={}, encoding="utf-8")
    check("可编码时 hint 为空", out.hint is None, out.hint)

    out = render(svg, columns=10, env={"COLORTERM": "truecolor", "NO_COLOR": "1"})
    check("NO_COLOR 时不出 ANSI", all("\x1b[" not in l for l in out.lines),
          out.lines)

    out = render("纯文本内容", columns=20, env={})
    check("纯文本 kind", out.kind == "text", out.kind)
    check("纯文本保留内容", out.lines == ("纯文本内容",), out.lines)

    try:
        render(svg, kind="bogus")
        check("非法 kind 抛 ValueError", False)
    except ValueError:
        check("非法 kind 抛 ValueError", True)

    out = render("<p>hello</p>", env={})
    check("HTML 片段识别为 html", out.kind == "html", out.kind)
    check("HTML 片段保留文本", any("hello" in l for l in out.lines), out.lines)

    out = render("<svg><rect></svg>", env={})
    check("坏 SVG 不抛异常", out.kind == "svg" and any(
        "无法渲染" in l for l in out.lines), out.lines)

    out = render(svg, columns=10, env={}, encoding="gb18030")
    check("gb18030 走半块", any("▀" in l or "█" in l for l in out.lines), out.lines)
    out = render(svg, columns=10, env={}, encoding="cp1252")
    check("cp1252 降级文本摘要", any("像素" in l for l in out.lines), out.lines)
    check("cp1252 降级不出半块", all("█" not in l for l in out.lines), out.lines)
    out = render(svg, columns=10, env={}, encoding="cp936")
    check("cp936 缺 ▀ 也降级", any("像素" in l for l in out.lines), out.lines)
    check("cp936 降级证据可回查",
          any("▀" in e and "cp936" in e for e in out.evidence), out.evidence)


# ═══════════════════════════════════════════════════════
# 6. 真实 SVG 样本
# ═══════════════════════════════════════════════════════

#: 真实 SVG 夹具：**本仓库自带的副本**，不读其它产品的文件。
#: 原文件来自 ``xlly-saas/dsh-app/favicon.svg``；来源与许可写在夹具文件头注释里。
_REAL_SVG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "fixtures", "svg", "favicon.svg")


def test_real_svg():
    print("\n[6] 真实 SVG 样本（不是自造的最小图形）")
    check("本地夹具存在（缺失即红：夹具是仓库文件，不该消失）",
          os.path.isfile(_REAL_SVG), _REAL_SVG)
    if not os.path.isfile(_REAL_SVG):
        return
    print("  样本：" + os.path.relpath(_REAL_SVG, ROOT))
    with open(_REAL_SVG, encoding="utf-8", errors="replace") as f:
        text = f.read()
    out = render_svg(text, columns=40)
    visible_text = any(_plain(line).strip() for line in out.lines)
    check("真实 svg 渲染出非空文本帧", bool(out.lines) and visible_text,
          out.lines[:2])
    check("真实 svg 有可见像素", out.bitmap.visible() > 0, out.bitmap.visible())
    check("真实 svg 未渲染清单为空", out.unsupported == (), out.unsupported)
    check("真实 svg 每行宽度与 dw 一致", _widths_ok(out.lines, out.widths),
          out.widths)
    check("真实 svg 不超目标列宽", all(w <= 40 for w in out.widths), out.widths)
    leaked = [l for l in out.lines if any(u in l for u in out.unsupported)]
    check("真实 svg 文本帧不含清单里的元素", not leaked, leaked[:2])


def main():
    test_capability()
    test_blocks()
    test_svg()
    test_html()
    test_render()
    test_real_svg()
    print("\n" + ("FAIL %d" % len(FAILS) if FAILS else "ALL PASS"))
    if FAILS:
        print("失败项：" + "；".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
