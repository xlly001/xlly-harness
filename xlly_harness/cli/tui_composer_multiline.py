# -*- coding: utf-8 -*-
"""TUI 输入框：多行编辑 / 粘贴净化 / 历史归一（R136.81）。

为什么单独一层
--------------
`cli/lineedit.py` 是「单行、按 Python 下标移动」的纯函数底座，CLI 的
RawInput / wui / 旧 TUI 三处都在用，不能为了 TUI 输入框把语义改掉。
但 TUI 输入框从 0.44 起就支持多行（``\\n`` 存在 composer 里），
单行语义在下面几件事上是错的：

  · ``Home`` / ``End`` 应停在**当前逻辑行**的首尾，不是整个缓冲区；
  · 方向键 / 退格 / Delete 应以**字素簇**为一步，不能把
    ``👩‍👩‍👧‍👦``（ZWJ 序列）或 ``é``（e + 组合附标）劈成两半；
  · 光标列号必须按**显示宽度**算，且零宽序列（ZWJ / VS16 / 组合附标 /
    肤色修饰符）不能各算一列 —— 否则中文/emoji 行越往后越偏。

本模块因此是 **TUI 输入框的唯一编辑引擎**：``edit()`` 先接管多行/字素
语义，词级操作仍委托 ``lineedit`` 的纯函数。CLI 侧继续直接调用
``lineedit``，不存在「TUI 里两套输入实现」。

依赖：纯标准库 + 项目内叶子模块（``lineedit`` / ``widths`` /
``tui.terminal.sanitize``）。不 import 任何渲染或状态模块，可脱离终端单测。
"""
from __future__ import annotations

import re
import unicodedata

from . import lineedit as LE
from .tui.terminal.sanitize import clean_text as _clean_text
from .widths import dw as _dw
from .widths import plain as _plain

#: TUI 历史导航视图的条数上限。与 ``cli/history.py::MAX_ITEMS`` 同值，
#: 由 ``tests/tui_input_multiline_test.py`` 断言两处不漂移。
HISTORY_CAP = 500

#: Ctrl+R 前缀检索一次最多列出多少条（避免面板过长）。
HISTORY_SEARCH_LIMIT = 50

_ZWJ = "\u200d"


# ══════════════════════════════════════════════════════════
# 宽度：字素簇 + 零宽序列
# ══════════════════════════════════════════════════════════
def _is_ri(ch):
    return 0x1F1E6 <= ord(ch) <= 0x1F1FF


def is_zero_width(ch):
    """这个码点是否**不占列**（组合附标 / ZWJ / 变体选择符 / 肤色修饰符…）。"""
    if not ch or ch == "\n":
        return False
    o = ord(ch)
    if unicodedata.combining(ch):
        return True
    if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return True
    # 变体选择符 / 组合用围栏
    if 0xFE00 <= o <= 0xFE0F or 0xE0100 <= o <= 0xE01EF:
        return True
    # emoji 肤色修饰符（单独出现也是 0 宽）
    if 0x1F3FB <= o <= 0x1F3FF:
        return True
    # emoji tag 序列
    if 0xE0020 <= o <= 0xE007F:
        return True
    # 谚文字母中/终声（与初声合成一个音节）
    if 0x1160 <= o <= 0x11FF:
        return True
    # 零宽空格 / 方向控制
    if 0x200B <= o <= 0x200F:
        return True
    return False


def clusters(text):
    """把文本切成字素簇：``\\n`` 单独成簇，ZWJ 序列/RI 国旗对整体成簇。"""
    s = str(text or "")
    out = []
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if ch == "\n":
            out.append("\n")
            i += 1
            continue
        if _is_ri(ch) and i + 1 < n and s[i + 1] != "\n" and _is_ri(s[i + 1]):
            out.append(s[i:i + 2])
            i += 2
            continue
        j = i + 1
        while j < n and s[j] != "\n" and is_zero_width(s[j]):
            j += 1
        while j < n and s[j - 1] == _ZWJ and s[j] != "\n":
            j += 1
            while j < n and s[j] != "\n" and is_zero_width(s[j]):
                j += 1
        out.append(s[i:j])
        i = j
    return out


def cluster_width(cl):
    """一个字素簇在终端里占几列（0 / 1 / 2）。

    [2026-11-10] 委托 ``cli.widths.dw``：宽度只允许一个事实源。
    本函数此前对簇内**所有**非零宽字符取 ``max()``，与 ``widths.py`` 明写的
    「簇内宽度由**首个基字符**的东亚宽度（EAW）属性决定」在「ASCII 基字符 +
    ZWJ + 宽字符尾」这类簇上给出不同答案（``a\\u200d中``：旧 2 / 新 1）。
    后果不是数字难看，是**光标落位与实际渲染列宽不一致**——下拉、退格、
    行尾都会错一格。``\\n`` 仍单独返回 0（``dw("\\n")`` 按「控制字符 1 列」算，
    那是整串口径，不是簇口径）。
    """
    if not cl or cl == "\n":
        return 0
    return _dw(cl)


def cells(text):
    """整段文本的显示宽度（不含 ``\\n``）。"""
    return sum(cluster_width(cl) for cl in clusters(text))


def wrap_cells(text, width):
    """按**字素簇显示宽度**折行；逐行返回，保留空行。"""
    width = max(1, int(width))
    out = []
    for line in str(text or "").split("\n"):
        cur, w = "", 0
        for cl in clusters(line):
            c = cluster_width(cl)
            if w + c > width and cur:
                out.append(cur)
                cur, w = cl, c
            else:
                cur += cl
                w += c
        out.append(cur)
    return out or [""]


def cursor_pos(text, cur, width=0):
    """光标落在第几行第几列（列是**显示列**，不是字符数）。

    ``width`` > 0 时按折行计算；``\\n`` 重置列号。与
    ``tui_composer_view.composer_layout`` 使用同一套宽度规则。
    """
    s = str(text or "")
    target = max(0, min(int(cur or 0), len(s)))
    line, col = 0, 0
    for cl in clusters(s[:target]):
        if cl == "\n":
            line, col = line + 1, 0
            continue
        c = cluster_width(cl)
        if width and col + c > int(width) and col > 0:
            line, col = line + 1, 0
        col += c
    return line, col


# ══════════════════════════════════════════════════════════
# 多行编辑
# ══════════════════════════════════════════════════════════
def _starts(text):
    """字素簇边界（含 0 与 len）。"""
    out = [0]
    acc = 0
    for cl in clusters(text):
        acc += len(cl)
        out.append(acc)
    return out


def prev_boundary(text, cur):
    s = str(text or "")
    c = max(0, min(int(cur or 0), len(s)))
    return max([b for b in _starts(s) if b < c], default=0)


def next_boundary(text, cur):
    s = str(text or "")
    c = max(0, min(int(cur or 0), len(s)))
    return min([b for b in _starts(s) if b > c], default=len(s))


def line_start(text, cur):
    s = str(text or "")
    c = max(0, min(int(cur or 0), len(s)))
    return s.rfind("\n", 0, c) + 1


def line_end(text, cur):
    s = str(text or "")
    c = max(0, min(int(cur or 0), len(s)))
    i = s.find("\n", c)
    return len(s) if i < 0 else i


def edit(buf, cur, kind, value=""):
    """TUI 输入框的编辑入口，返回 ``(新 buf, 新 cur, 是否处理)``。

    与 ``lineedit.edit`` 同名同形状，可直接替换；差异：
      · ``home``/``end``/``ctrl_a``/``ctrl_e`` —— **当前逻辑行**首尾；
      · ``ctrl_home``/``ctrl_end`` —— 整个缓冲区首尾；
      · ``ctrl_u``/``ctrl_k`` —— 删到**当前行**首/尾；
      · 左右/退格/Delete —— 以字素簇为一步；
      · 词级键继续委托 ``lineedit``（同一条实现，不复制）。
    """
    b = str(buf or "")
    c = max(0, min(int(cur or 0), len(b)))
    if kind == "char":
        nb, nc = LE.insert(b, c, str(value or ""))
        return nb, nc, True
    if kind == "newline":
        nb, nc = LE.insert(b, c, "\n")
        return nb, nc, True
    if kind == "left":
        return b, prev_boundary(b, c), True
    if kind == "right":
        return b, next_boundary(b, c), True
    if kind in ("home", "ctrl_a", "line_home"):
        return b, line_start(b, c), True
    if kind in ("end", "ctrl_e", "line_end"):
        return b, line_end(b, c), True
    if kind in ("buf_home", "ctrl_home"):
        return b, 0, True
    if kind in ("buf_end", "ctrl_end"):
        return b, len(b), True
    if kind == "backspace":
        p = prev_boundary(b, c)
        return b[:p] + b[c:], p, True
    if kind == "delete":
        n = next_boundary(b, c)
        return b[:c] + b[n:], c, True
    if kind == "ctrl_u":
        s = line_start(b, c)
        return b[:s] + b[c:], s, True
    if kind == "ctrl_k":
        e = line_end(b, c)
        return b[:c] + b[e:], c, True
    return LE.edit(b, c, kind, value)


# ══════════════════════════════════════════════════════════
# 粘贴净化
# ══════════════════════════════════════════════════════════
def _is_ctl(ch):
    o = ord(ch)
    return o < 0x20 or 0x7F <= o <= 0x9F


def sanitize_paste(text):
    """把粘贴内容变成**纯可见文本**：换行保留，其余控制字节全部丢弃。

    红线（用户反复强调「粘进去乱了」）：粘贴的字节只能是文本，
    永远不能被当成按键执行 —— 所以 ``ESC`` / ``\\r`` / ``Ctrl+C``
    在这里就被吃掉，后面没有任何一层会再把它解释成
    「取消」「提交」「中断」。

    顺序很关键：先 ``plain``（CSI/OSC 需要终止符还在才能整段识别），
    再 ``clean_text``（鼠标残段 + C0），最后兜底删 ESC / C1。
    """
    s = str(text or "")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    try:
        s = _plain(s)
    except Exception:                                        # noqa: BLE001
        pass
    s = _clean_text(s)
    s = s.replace("\x1b", "")
    return "".join(ch for ch in s
                   if ch in ("\n", "\t") or not _is_ctl(ch))


# ══════════════════════════════════════════════════════════
# 历史：去重 / 上限 / 前缀检索
# ══════════════════════════════════════════════════════════
def normalize_history(items, cap=HISTORY_CAP):
    """按「最近的保留」去重并截到 ``cap`` 条；保持输入顺序（旧→新）。

    ``tui_composer.self.history`` 是旧→新；同一条输入重复提交多次时，
    只保留**最近一次**的位置（与 shell 的 ``HIST_IGNORE_DUPS`` 直觉一致）。
    """
    seen = set()
    out = []
    for it in reversed(list(items or [])):
        s = "" if it is None else str(it)
        if not s.strip() or s in seen:
            continue
        seen.add(s)
        out.append(s)
        if len(out) >= max(1, int(cap)):
            break
    out.reverse()
    return out


def prefix_search(items, prefix, limit=HISTORY_SEARCH_LIMIT):
    """Ctrl+R 前缀检索：从新到旧返回**以 prefix 开头**的条目。"""
    p = str(prefix or "")
    out = []
    for it in reversed(list(items or [])):
        s = "" if it is None else str(it)
        if not s.strip():
            continue
        if p and not s.startswith(p):
            continue
        out.append(s)
        if len(out) >= max(1, int(limit)):
            break
    return out


# ══════════════════════════════════════════════════════════
# 选中红线：只压背景 SGR
# ══════════════════════════════════════════════════════════
_SGR = re.compile(r"\x1b\[([0-9;]*)m")
_BG_SIMPLE = frozenset([str(n) for n in range(40, 48)]
                       + [str(n) for n in range(100, 108)] + ["49"])


def _strip_bg_params(params):
    """删掉 SGR 参数里的背景项；返回保留串（None 表示整条序列可丢）。"""
    if not params:
        return None
    parts = params.split(";")
    out = []
    i = 0
    while i < len(parts):
        p = parts[i]
        if p in _BG_SIMPLE:
            i += 1
            continue
        if p == "48":
            nxt = parts[i + 1] if i + 1 < len(parts) else ""
            if nxt == "5":
                i += 3
                continue
            if nxt == "2":
                i += 5
                continue
            i += 1
            continue
        out.append(p)
        i += 1
    if not out:
        return None
    return ";".join(out)


def strip_bg_sgr(text):
    """去掉**背景色** SGR，保留前景/字形属性（红线断言用）。

    选中态只允许插入背景 SGR；把背景参数摘掉后，整帧必须与未选中帧
    逐字节相等。``\\x1b[m`` / ``\\x1b[0m`` 是全局重置（同时影响前景），
    必须原样保留，否则该断言会因「重置被删」而假通过。
    """
    def _repl(m):
        params = m.group(1)
        if params == "":
            return "\x1b[m"
        rest = _strip_bg_params(params)
        if rest is None:
            return ""
        return "\x1b[" + rest + "m"
    return _SGR.sub(_repl, str(text or ""))
