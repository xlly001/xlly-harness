"""字形表与编码降级（原 ``cli/ui_spec.py`` 第二/四节，R136.96 下沉）。

本模块把「当前输出编码能否编出这个字形」的判定收敛到一处，并给出
unicode / ASCII 双编码字形。``cli/ui_spec.py`` 原样重导出下列符号，
既有 ``U.glyph(...)`` / ``U.GLYPHS`` 调用点零改动。

零第三方依赖；不 import ``ui_spec``（避免循环）。
"""
from __future__ import annotations

import os
import sys

_RST = "\033[0m"

# ═══════════════════════════════════════════════════════
# 二、字形表（unicode 优先，纯 ASCII 终端自动降级）
# ═══════════════════════════════════════════════════════
# 规范要求「颜色 + 字形」双编码：关掉颜色（NO_COLOR / 管道）时，
# 字形仍能把角色区分开，纯文本日志也可读。
GLYPHS = {
    "rail":        ("▌", "|"),      # 正文左轨道
    "rail_thin":   ("┃", "|"),      # 细轨道（备用）
    "bullet":      ("•", "-"),      # 无序列表
    "kv":          ("·", "-"),      # 键值对分隔 / 窄表降级
    "quote":       ("▎", "|"),      # 引用条
    "heading":     ("▍", "#"),      # 标题条
    "code_badge":  ("▸", ">"),      # 代码块徽标
    "gutter_sep":  ("┆", "|"),      # 行号与代码之间
    "cont":        ("↳", ">"),      # 折行续行
    "tool_dot":    ("●", "*"),      # 工具调用
    "result":      ("⎿", "->"),     # 工具结果
    "arrow":       ("→", "->"),     # 意图旁白
    "ok":          ("✓", "+"),      # 成功
    "cross":       ("✗", "x"),      # 失败
    "warn":        ("▲", "!"),      # 警告
    "ellipsis":    ("…", "..."),    # 截断
    "top":         ("╭", "+"),      # 框角
    "topright":    ("╮", "+"),
    "bottom":      ("╰", "+"),
    "bottomright": ("╯", "+"),
    "vert":        ("│", "|"),
    "horiz":       ("─", "-"),
    "tbl_tl":      ("┌", "+"),
    "tbl_tr":      ("┐", "+"),
    "tbl_bl":      ("└", "+"),
    "tbl_br":      ("┘", "+"),
    "tbl_v":       ("│", "|"),
    "tbl_h":       ("─", "-"),
    "tbl_l":       ("├", "+"),
    "tbl_r":       ("┤", "+"),
    "tbl_t":       ("┬", "+"),
    "tbl_b":       ("┴", "+"),
    "tbl_x":       ("┼", "+"),
}

def _truthy(name):
    v = os.environ.get(name)
    return v is not None and str(v).strip().lower() not in ("", "0", "false", "no", "off")

def _ascii_mode():
    """是否降到纯 ASCII 字形。

    [2026-10-26 用户反馈「云端界面满屏横线」] 原来按**编码名**一刀切：gbk/cp936/
    mbcs 一律当 ASCII 降级。实测 GBK 能完整编码制表符与常用符号
    （`─`→A9A4、`╭`→A8q、`█`→A884、`●`→A1F1、`→`→A1FA），中文 Linux 的
    locale 恰好常是 cp936/GBK —— 于是整个界面被降级成 `-`/`+`，用户看到的就是
    「一行行横线、框线全没了」。现在改成**按实际可编码性判定**：能编 `─` 就保留
    Unicode 框线；只有真正的 ASCII 编码（或显式开关）才降级。
    """
    if _truthy("XLLY_CLI_ASCII"):
        return True
    enc = (getattr(sys.stdout, "encoding", None) or "").lower()
    if "utf" in enc:
        return False
    if not enc:
        return False
    # 显式 ASCII：一定要降级
    if enc in ("ascii", "us-ascii"):
        return True
    # 其余编码按能力判定：**先测框线**（决定「满屏横线」的主因），
    # 再测块元素/常用符号。注意不能把 GBK 编不了的字形混进第一组：
    # GBK 能编 `─│╭▌●` 但**编不了 `✓`(U+2713)** —— 首轮修复就踩了这个坑，
    # 一个不支持的字符把整组判死，等于没修。
    try:
        for ch in ("─", "│", "╭", "╮", "╰", "╯", "┌", "┐", "▌", "▍"):
            ch.encode(enc)
    except (UnicodeEncodeError, LookupError):
        return True
    # 框线能编就保留 Unicode 版式；零散符号各自有 ASCII 备选，单独降级即可。
    return False


def _encodable(ch):
    """当前输出编码能否编出这个字符。

    [2026-10-26 专家团] `_ascii_mode()` 只测 10 个**框线**字符，从不检查
    每个字形自己的字符能否编出。实测 GBK 下 `GLYPHS` 有 6 条编不出
    （`•`(U+2022) `▸` `↳` `⎿` `✓` `✗`），而 `_ascii_mode()` 返回 False
    → `glyph()` 原样返回 unicode 版 → 渲染帧整行在写 stdout 时抛
    `UnicodeEncodeError`（或被终端替换成 `?`）。这是上次「满屏横线」
    同一根因的第二处残留：那轮修了框线集，符号集没修。
    这里改成**逐字形**判定：编不出就用该字形自己的 ASCII 备选。
    """
    enc = (getattr(sys.stdout, "encoding", None) or "").lower()
    if not enc:
        return True                 # 拿不到编码就别保守降级（_ascii_mode 同口径）
    try:
        ch.encode(enc)
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def unicode_ok():
    return not _ascii_mode()


#: [2026-10-26 专家团] 帧级**编码兜底表**：当前输出编码编不出的字形 → ASCII 备选。
#:
#: 为什么放帧出口而不是逐个改调用点：`glyph()` 已按字形降级，但渲染层里仍有
#: 大量**硬编码字面量**（侧栏把手 `‹`/`›`、筛选行 `❯`、完成标记 `✓`、
#: 进度条 `▓`、工具图标 `◈` 等）绕过 `glyph()`。GBK/CP936 终端下这些字符
#: 编不出，整帧某行写 stdout 会抛 `UnicodeEncodeError`（或被替换成 `?`）。
#: 与其追几十个调用点（且随时会新增），不如在**唯一出口**兜底一次：
#: 只有行里真的含"编不出的字符"才做替换，正常 UTF-8 帧零开销。
#:
#: [2026-10-26 第六刀] 原在 `tui_app.py`（渲染层共享命名空间已破行数棘轮）；
#: 迁到 ui_spec —— 编码/字形本来就是本模块的契约，调用方仍只有帧出口一处。
ENC_FALLBACK = {
    "\u2039": "<", "\u203a": ">",      # ‹ › 侧栏把手
    "\u276f": ">", "\u276e": "<",      # ❯ ❮ 筛选行
    "\u2713": "+", "\u2717": "x",      # ✓ ✗ 完成/失败
    "\u25d3": "=", "\u2591": ".",      # ▓ ░ 进度条
    "\u25c8": "*", "\u25a4": "#", "\u25a6": "#",   # ◈ ▤ ▦
    "\u2726": "*", "\u2699": "&", "\u2295": "+", "\u2731": "*",
    "\u21b3": ">", "\u23bf": ">",      # ↳ ⎿ 续行/结果
    "\u25b8": ">", "\u2022": "-",      # ▸ • 徽标/列表
    "\u25b6": "*",                     # ▶ 聚焦标记（替换行内自带 ▸ 时用；
                                       #   不能用 ">"，会与 ▸ 的兜底撞车）
    "\u25be": "v", "\u25b4": "^",      # ▾ ▴ 「更多」/折叠指示
    "\u2502": "|", "\u2500": "-",      # │ ─（GBK 编得出，防其它编码）
}


def enc_fix(ln):
    """把当前输出编码**编不出**的字形换成 ASCII 备选（帧级兜底）。

    [2026-10-26] 只处理 `ENC_FALLBACK` 登记过的字符，且只在真的编不出时才换；
    UTF-8/真彩终端完全不受影响（`_encodable` 直接返回 True）。
    """
    if not ln:
        return ln
    _bad = [ch for ch in ln if not _encodable(ch) and ch in ENC_FALLBACK]
    if not _bad:
        return ln
    for _ch in set(_bad):
        ln = ln.replace(_ch, ENC_FALLBACK[_ch])
    return ln


def glyph(name, name_if_missing=None):
    """取字形：unicode 可用且**当前编码编得出**时用表里第一个，否则用 ASCII 备选。"""
    pair = GLYPHS.get(name)
    if not pair:
        return name_if_missing if name_if_missing is not None else name
    if _ascii_mode():
        return pair[1]
    # [2026-10-26] 框线能编 ≠ 所有字形都能编：逐字形兜底到 ASCII 备选。
    return pair[0] if _encodable(pair[0]) else pair[1]
