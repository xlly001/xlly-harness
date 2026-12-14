# -*- coding: utf-8 -*-
"""终端图形能力探测（纯函数 + 可注入 env，零终端 I/O）。

背景
----
用户问过「终端能显示 html 或者 svg 级别的图形化吗」。答案不是能/不能，
而是**分级降级**：能用图形协议就用协议，不能用就用半块字符，再不行就给
结构化文本摘要。降级的前提是先知道自己处在哪一级——本模块只负责这一件事。

分级表（高 -> 低，见 ``TIERS``）
--------------------------------
============  ======================  ==========================  ==================
等级          判定证据                本包能渲染到什么程度        失败时的降级路径
============  ======================  ==========================  ==================
kitty         KITTY_WINDOW_ID /       协议可用；本包统一降为      半块 -> 文本摘要
              TERM 含 kitty           彩色半块（协议编码留给上层）
iterm2        TERM_PROGRAM=iTerm.app  同上                        半块 -> 文本摘要
sixel         TERM 含 sixel / DA1=4   同上                        半块 -> 文本摘要
truecolor     COLORTERM=24bit/         彩色半块（▀▄█ + 24 位 ANSI） 无 ANSI -> 单色半块
              truecolor / TERM 含     （NO_COLOR 时强制单色）
              direct
plain         以上都不满足 /          单色半块（无 ANSI）          字形不可编码 ->
              TERM=dumb                                            结构化文本摘要
============  ======================  ==========================  ==================

为什么协议级也只输出半块
------------------------
本项目的帧渲染（``cli/widths.py``）把 APC/OSC/DCS 序列一律按零宽处理，裁剪、
折行、命中矩形都按字符列计算。位图协议序列无法「按行裁切」，直接塞进帧里会被
拦腰切断或被终端当成垃圾字节。因此**协议级只作能力标记**，帧内统一走半块；
真正要贴原图时由全屏视图（不裁剪、不拼帧）自行使用该标记。这是有意的范围
边界，不是漏实现。

探测纪律
--------
  · 不读真实终端：默认只取 ``os.environ`` 的快照，测试传字典即可；
  · 不发查询、不等响应：DA1 由调用方（或上层）传入，本模块只做纯解析；
  · 判定必须带证据：``Capability.evidence`` 逐条写明是哪条证据让它这么判，
    便于用户回报「明明支持却没识别」。没有证据等于没判。

逐字形探测（不是「非 UTF-8 一刀切」）
------------------------------------
半块渲染只用到固定几个字形，能不能显示取决于**终端编码能不能编码这几个字形**，
而不是「是不是 UTF-8」。所以 ``detect`` 对 ``REQUIRED_GLYPHS`` 逐个
``ch.encode(codec, "strict")``：**全部通过才走半块**，任一失败就把
「哪个字形（U+XXXX）在哪个编码下失败」写进 ``evidence``。
编码来源优先级：显式 ``encoding`` 参数 > ``PYTHONIOENCODING`` > ``LC_ALL`` /
``LC_CTYPE`` / ``LANG`` 的 ``.编码`` 段（``C`` / ``POSIX`` 视为 ascii）> 无证据按 utf-8。

``REQUIRED_GLYPHS`` 只收**渲染器真正会输出**的四个字形（``▀``/``▄``/``█``/空格）。
框线字符（``BOX_GLYPHS``）当前**一处都没被输出**（只在 ``html.py`` 的注释里出现），
所以不参与「能不能画图」的闸门：拿没在用的字形去要求终端，换来的只是**误降级**。

实测（Python 3，``for c in REQUIRED_GLYPHS: c.encode(codec, "strict")``）
-----------------------------------------------------------------------
  · ``utf-8`` / ``gb18030`` / ``cp437`` ：全部通过 -> 半块可用；
  · ``cp936``（Windows 中文默认）      ：**缺 ``▀`` U+2580**（``▄``/``█`` 都在）
    -> 半块不可用。GB2312 只收了 ``▄``（U+2584）与 ``█``（U+2588），没收上半块；
  · ``cp932``                         ：缺 ``▀▄█``；
  · ``cp1252`` / ``ascii``            ：全缺。

为什么不用 ``▄`` + 前景/背景互换来救 ``cp936``（结论成立，但理由要精准）
---------------------------------------------------------------------
``▀`` = 上半前景、下半背景；``▄`` = 下半前景、上半背景。两者**只在「两半都实心」时**
逐像素等价（互换前景/背景即可）。但 ``blocks._cell`` 还有第三种形态：
**一半有像素、另一半是 ``None``（透明）**，此时只设前景、不设背景，让终端底色透出。
``▄`` 必须设背景色，一设就把本该透明的那半画了 —— 这一形态 ``▀`` 无可替代。
而它在本渲染器里**不是边角**：``Bitmap`` 的像素类型就是 ``Optional[Color]``，
SVG 光栅化只给命中图形的地方上色，凡是圆形/路径边缘、以及奇数像素高的最后一行
（``bmp.at(x, y + 1)`` 越界返回 ``None``）都会落进这一形态。所以「换 ``▄``」只能覆盖
一部分格子，不是零成本的等价替换。
真正的决策理由不是什么「没有精确替代」的全称判断，而是：**现代 Windows Terminal
默认 UTF-8，``chcp 936`` 是遗产口径**，为它改一套渲染语义不值当。

可编码 ≠ 排版安全（``unicode_blocks`` 只回答「编得出来」）
--------------------------------------------------------
``▀``/``▄``/``█`` 与 U+2500–U+257F 框线字符**全部是 East_Asian_Width = Ambiguous**。
本项目 ``widths.dw`` 按 1 列算（A 类在非 CJK 语境按 1 列是通行口径），但 CJK 宽度
终端会把它们画成 2 列。所以 ``unicode_blocks=True`` 的含义**仅限**「这些字形在该编码
下能落地」，不保证排版宽度。两者分开命名：``unicode_blocks``（可编码）与
``width_ambiguous``（宽度可能 2 列的 A 类字形清单）。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from enum import IntEnum
from typing import Mapping, Optional, Tuple


class Level(IntEnum):
    """能力等级：数值越大能力越强，可直接比较（``>=``）。"""

    PLAIN = 0
    TRUECOLOR = 1
    SIXEL = 2
    ITERM2 = 3
    KITTY = 4

    @property
    def label(self) -> str:
        return _LEVEL_LABEL[self]


_LEVEL_LABEL = {
    Level.PLAIN: "plain",
    Level.TRUECOLOR: "truecolor",
    Level.SIXEL: "sixel",
    Level.ITERM2: "iterm2",
    Level.KITTY: "kitty",
}


@dataclass(frozen=True)
class Tier:
    """一级能力：判定证据 + 渲染程度 + 降级路径（分级表的行）。"""

    level: Level
    name: str
    evidence: str
    renders: str
    fallback: str


TIERS: Tuple[Tier, ...] = (
    Tier(Level.KITTY, "Kitty 图形协议",
         "KITTY_WINDOW_ID 非空 / TERM 含 kitty",
         "协议级位图；本包统一输出彩色半块",
         "半块 -> 结构化文本摘要"),
    Tier(Level.ITERM2, "iTerm2 内联图片",
         "TERM_PROGRAM=iTerm.app",
         "协议级位图；本包统一输出彩色半块",
         "半块 -> 结构化文本摘要"),
    Tier(Level.SIXEL, "Sixel",
         "TERM 含 sixel / DA1 属性含 4",
         "协议级位图；本包统一输出彩色半块",
         "半块 -> 结构化文本摘要"),
    Tier(Level.TRUECOLOR, "24 位真彩",
         "COLORTERM=24bit|truecolor 或 TERM 含 direct",
         "彩色半块（▀▄█ + 24 位 ANSI 双色）",
         "无 ANSI -> 单色半块"),
    Tier(Level.PLAIN, "基础文本",
         "以上都不满足 / TERM=dumb / 无可识别证据",
         "单色半块（▀▄█，无 ANSI）",
         "字形不可编码 -> 结构化文本摘要"),
)


@dataclass(frozen=True)
class Capability:
    """一次探测的结论。所有字段都是证据可回查的。

    注意两个「字形」字段的语义**不同**，不许互相替代：
      · ``unicode_blocks``：``REQUIRED_GLYPHS`` 在该编码下**编得出来**（仅此而已）；
      · ``width_ambiguous``：这些字形是 East_Asian_Width = Ambiguous，CJK 宽度终端
        可能按 2 列画。``unicode_blocks=True`` **不等于**「排版安全」。
    """

    level: Level
    evidence: Tuple[str, ...] = ()
    truecolor: bool = False
    ansi_color: bool = False
    unicode_blocks: bool = True
    term: str = ""
    term_program: str = ""
    color_term: str = ""
    notes: Tuple[str, ...] = ()
    #: 半块可用性探测实际使用的编码名（空串 = 没走到编码探测）。
    encoding: str = ""
    #: 在该编码下编码失败的半块字形（``unicode_blocks=False`` 时至少一个）。
    missing_glyphs: Tuple[str, ...] = ()
    #: 本包会输出、且 EAW=Ambiguous 的字形（CJK 宽度终端可能占 2 列）。
    width_ambiguous: Tuple[str, ...] = ()

    @property
    def protocol(self) -> str:
        """协议名：kitty / iterm2 / sixel / ansi24 / ansi。"""
        if self.level >= Level.KITTY:
            return "kitty"
        if self.level >= Level.ITERM2:
            return "iterm2"
        if self.level >= Level.SIXEL:
            return "sixel"
        return "ansi24" if self.truecolor else "ansi"

    def supports(self, level: Level) -> bool:
        return self.level >= level

    def describe(self) -> str:
        """一行结论（带证据），用于日志/用户回报。"""
        ev = "；".join(self.evidence) or "无"
        return "%s（证据：%s；真彩=%s；半块=%s）" % (
            self.level.label, ev,
            "是" if self.ansi_color else "否",
            "是" if self.unicode_blocks else "否",
        )


def _s(env: Mapping[str, str], key: str) -> str:
    v = env.get(key, "")
    return v if isinstance(v, str) else str(v)


def _lower(v: str) -> str:
    return v.strip().lower()


#: DA1（Primary Device Attributes）响应形如 ``ESC [ ? 62 ; 4 ; 6 c``。
_DA1_RE = re.compile(r"\x1b\[\?([0-9;]*)c")


def _da1_attrs(da1: Optional[str]) -> Tuple[int, ...]:
    """解析 DA1 响应里的属性号；非 DA1 文本返回空元组（不猜）。"""
    if not da1:
        return ()
    m = _DA1_RE.search(str(da1))
    if not m:
        return ()
    out = []
    for part in m.group(1).split(";"):
        part = part.strip()
        if part.isdigit():
            out.append(int(part))
    return tuple(out)


#: 半块渲染真正会用到的字符：三个块字符 + 空格（透明格）。
_HALF_BLOCKS = ("▀", "▄", "█", " ")

#: 框线字符：**当前没有被任何渲染路径输出**（只在 ``html.py`` 的注释里出现）。
#: 保留为常量是为了两件事：① 记录它们同属 EAW=Ambiguous（宽度口径）；② 将来
#: 真加画布边框时不必再抄一份。它们**不参与**「能不能画图」的闸门，见模块文档。
BOX_GLYPHS = ("─", "│", "┌", "┐", "└", "┘", "├", "┤", "┬", "┴", "┼")

#: 逐字形可编码探测的全集：只收**渲染器真正会输出**的字形。
REQUIRED_GLYPHS = _HALF_BLOCKS

#: EAW=Ambiguous 的字形（CJK 宽度终端可能按 2 列画）。
#: 下面这 14 个是**实测**结果（``unicodedata.east_asian_width`` 逐个查，全部为 A），
#: 由 ``tests/gfx_test.py`` 复核；本模块不调用 EAW（``cli/`` 内只有 ``widths.py``
#: 允许碰宽度判断，见 ``tests/width_single_source_test.py``）。
WIDTH_AMBIGUOUS_GLYPHS = ("▀", "▄", "█") + BOX_GLYPHS


def _codec_of_locale(value: str) -> Optional[str]:
    """从 ``zh_CN.GBK`` / ``C`` / ``en_US.UTF-8@mod`` 取出编码名。

    ``en_US`` 这类**没写编码**的 locale 不作为证据（``None``）；``C`` / ``POSIX``
    是 ascii 的别名，必须当成明确证据——否则会退回 utf-8 兜底，把纯 ASCII
    终端误判成能画半块。
    """
    v = (value or "").strip()
    if not v:
        return None
    v = v.split("@", 1)[0]
    if "." in v:
        return v.rsplit(".", 1)[1] or None
    if v.upper() in ("C", "POSIX"):
        return "ascii"
    return None


def _codec_candidates(env: Mapping[str, str],
                      encoding: Optional[str]) -> Tuple[Tuple[str, str], ...]:
    """编码候选（优先级从高到低），每项 ``(编码名, 证据标签)``。"""
    out = []
    if encoding:
        out.append((str(encoding), "param:encoding=%s" % encoding))
    io = _s(env, "PYTHONIOENCODING")
    if io:
        name = io.split(":", 1)[0].strip()      # 去掉 ``:surrogateescape``
        if name:
            out.append((name, "env:PYTHONIOENCODING=%s" % io))
    for key in ("LC_ALL", "LC_CTYPE", "LANG"):
        raw = _s(env, key)
        name = _codec_of_locale(raw) if raw else None
        if name:
            out.append((name, "env:%s=%s" % (key, raw)))
    if not out:
        out.append(("utf-8", "无编码环境变量，按 utf-8"))
    return tuple(out)


def _block_glyphs(env: Mapping[str, str],
                  encoding: Optional[str]) -> Tuple[bool, str, str, Tuple[str, ...]]:
    """逐字形探测：**全部可编码**才认半块，任一失败就点名「哪个字形 / 哪个编码」。

    返回 ``(可用, 证据, 编码名, 缺失字形)``。缺失字形要一路带到 ``Capability``，
    因为用户看见的不能只是「没有图」——降级提示得说清是哪个字形缺了。
    """
    codec, label = _codec_candidates(env, encoding)[0]
    missing = []
    for ch in REQUIRED_GLYPHS:
        try:
            ch.encode(codec, "strict")
        except LookupError:
            return (False, "block-glyphs:%s 不是已知编码（%s）" % (codec, label),
                    codec, ())
        except UnicodeEncodeError:
            if ch not in missing:
                missing.append(ch)
    if missing:
        first = missing[0]
        return (False, "block-glyphs:U+%04X『%s』在 %s 下不可编码（%s）" % (
            ord(first), first, codec, label), codec, tuple(missing))
    return (True, "block-glyphs:%s 可编码 %d 个字形（%s）" % (
        codec, len(REQUIRED_GLYPHS), label), codec, ())


#: 半块降级的用户可见提示 key（TUI 侧 toast/状态行用）。
#: 占位符：``{encoding}`` 编码名、``{glyphs}`` 缺失字形。
#: 10 语种文案由 i18n owner 登记；本包只给 key 与参数，不硬编码任何中文。
ENCODING_HINT_KEY = "tui.gfx.encoding_unsupported"


def degradation_hint(cap: Capability) -> Optional[Tuple[str, dict]]:
    """把「为什么没有图」整理成 ``(i18n key, 参数)``；半块可用时返回 ``None``。

    只在**降级**时给提示：能画图却弹一句「编码不支持」是噪声。参数里的
    ``glyphs`` 用空格分隔（``▀`` 这种单字形也能直接显示）。
    """
    if cap.unicode_blocks:
        return None
    return ENCODING_HINT_KEY, {
        "encoding": cap.encoding or "unknown",
        "glyphs": " ".join(cap.missing_glyphs) or "?",
    }


def hint_once(hint: Optional[Tuple[str, dict]],
              seen: set) -> Optional[Tuple[str, dict]]:
    """同一编码只给一次提示（``seen`` 由调用方持有，进程/会话粒度自己定）。

    去重键是**编码名**而不是 key：同一个 key 下换一个编码仍是新信息。
    调用方每次渲染都可以无脑调它，绝不刷屏。
    """
    if not hint:
        return None
    key = hint[1].get("encoding", "")
    if key in seen:
        return None
    seen.add(key)
    return hint


def _protocol_level(env: Mapping[str, str], term: str, term_program: str,
                    attrs: Tuple[int, ...], evidence: list,
                    notes: list) -> Level:
    """kitty -> iterm2 -> sixel：只认显式证据，不按 TERM 猜。"""
    kitty_id = _s(env, "KITTY_WINDOW_ID")
    if kitty_id:
        evidence.append("env:KITTY_WINDOW_ID=%s" % kitty_id)
        return Level.KITTY
    if "kitty" in term:
        evidence.append("env:TERM=%s（含 kitty）" % term)
        return Level.KITTY
    if term_program == "kitty":
        evidence.append("env:TERM_PROGRAM=kitty")
        return Level.KITTY
    if term_program == "iterm.app":
        evidence.append("env:TERM_PROGRAM=iTerm.app")
        return Level.ITERM2
    if "iterm" in term_program:
        evidence.append("env:TERM_PROGRAM=%s（含 iterm）" % term_program)
        return Level.ITERM2
    if "sixel" in term:
        evidence.append("env:TERM=%s（含 sixel）" % term)
        return Level.SIXEL
    if 4 in attrs:
        evidence.append("da1:属性 4（Sixel）")
        return Level.SIXEL
    if attrs:
        notes.append("DA1 无 Sixel 属性")
    return Level.PLAIN


def detect(env: Optional[Mapping[str, str]] = None,
           da1: Optional[str] = None,
           encoding: Optional[str] = None) -> Capability:
    """探测终端能力。

    参数
    ----
    env : 环境变量映射。``None`` 时取 ``os.environ`` 快照；测试直接喂字典，
          本函数不会回读真实环境。
    da1 : 可选的 DA1 响应原文（例如 ``"\\x1b[?62;4;6c"``）。属于终端查询结果，
          不在本模块内发起 I/O。
    encoding : 可选的输出编码名（生产侧可传 ``sys.stdout.encoding``）。优先级
          高于环境变量；Windows 中文控制台的 ``cp936`` 通常不在环境变量里，
          只能由调用方显式传入，否则按 utf-8 兜底处理。

    判定顺序 kitty -> iterm2 -> sixel -> truecolor -> plain，先命中先返回；
    ``TERM=dumb`` 直接按纯文本处理（连 ANSI 都不该发）。半块是否可用不看
    「是不是 UTF-8」，而是逐字形 ``REQUIRED_GLYPHS`` 的严格可编码探测。
    """
    if env is None:
        env = dict(os.environ)
    term = _lower(_s(env, "TERM"))
    term_program = _lower(_s(env, "TERM_PROGRAM"))
    color_term = _lower(_s(env, "COLORTERM"))
    evidence = []
    notes = []
    truecolor = False

    if term == "dumb":
        level = Level.PLAIN
        evidence.append("env:TERM=dumb（按纯文本处理，不发 ANSI）")
    else:
        level = _protocol_level(env, term, term_program, _da1_attrs(da1),
                                evidence, notes)
        truecolor = color_term in ("truecolor", "24bit") or "direct" in term \
            or "24bit" in term
        # 协议级终端（kitty/iTerm2/Sixel）本身具备真彩能力
        if level >= Level.SIXEL:
            truecolor = True
        if level < Level.TRUECOLOR and truecolor:
            level = Level.TRUECOLOR
            if color_term:
                evidence.append("env:COLORTERM=%s" % color_term)
            else:
                evidence.append("env:TERM=%s（含 direct/24bit 或协议级终端）" % term)
        if level == Level.PLAIN:
            if not term:
                evidence.append("无 TERM")
            else:
                evidence.append("env:TERM=%s（无可识别图形证据）" % term)

    no_color = _s(env, "NO_COLOR") != ""
    if no_color:
        notes.append("NO_COLOR 已设置：强制单色半块")
    ansi_color = level >= Level.TRUECOLOR and truecolor and not no_color

    unicode_blocks, unicode_evidence, codec, missing = _block_glyphs(env, encoding)
    evidence.append(unicode_evidence)
    evidence.append(
        "width-ambiguous:%d 个字形 EAW=A（%d 个块字符 + %d 个框线），"
        "CJK 宽度终端可能占 2 列——「可编码」不等于「排版安全」" % (
            len(WIDTH_AMBIGUOUS_GLYPHS), len(_HALF_BLOCKS) - 1, len(BOX_GLYPHS)))

    return Capability(
        level=level,
        evidence=tuple(evidence),
        truecolor=truecolor,
        ansi_color=ansi_color,
        unicode_blocks=unicode_blocks,
        term=term,
        term_program=term_program,
        color_term=color_term,
        notes=tuple(notes),
        encoding=codec,
        missing_glyphs=missing,
        width_ambiguous=WIDTH_AMBIGUOUS_GLYPHS,
    )


def describe_tiers() -> str:
    """分级表文本（供文档/帮助/摘要复用，避免第二份手抄表格）。"""
    lines = ["能力等级  判定证据                         渲染程度                    降级路径"]
    for t in reversed(TIERS):
        lines.append("%-9s %-31s %-26s %s" % (
            t.level.label, t.evidence, t.renders, t.fallback))
    return "\n".join(lines)
