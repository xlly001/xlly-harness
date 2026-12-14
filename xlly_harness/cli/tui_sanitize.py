# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：外部文本清洗与帧出口转义白名单。

从 `tui_app.py` 整段下沉。分三层，职责不同：
  · `clean_text` / `clean_external` —— **入口**：工具输出、命令输出、历史回放、
    输入框正文都不可信，先把 CRLF/Tab/C0 归一，再把 ESC 序列整段删掉；
  · `_clean_frame_line` —— **帧级兜底**：漏网的控制字符（含裸 `\r`）逐行清掉；
  · `_strip_foreign_esc` —— **出口白名单**：只放行 SGR 与**成对**的 http(s) OSC8
    （落单的链接开/闭整段删掉，见 `balance_osc8`）。

[2026-10-25 安全审计] 裸 CSI/OSC（`\x1b[2J` 清屏、`\x1b]52;` 写剪贴板、
`\x1b[?25l` 藏光标）以前会原样写进终端，既能让底部不可见，也能改剪贴板/伪造链接。
[2026-10-31 用户反馈「整屏横虚线」] 白名单只放行 SGR 与成对 OSC8，帧出口
（`render_frame`）在裁剪之后再配对一次 —— 裁剪可能切掉闭合序列。
"""
from __future__ import annotations

import re

from . import ui_spec as U


#: 除 ESC(0x1b)、换行、以及已单独处理的 \r\t 之外的控制字符。
#: **用正则，别用 Python 循环**：逐字符判断会让每帧多花 1~1.5ms。
#: 注意区间必须跳过 0x1b（ESC）—— 早期版本写成 \x0b-\x1f 把 ESC 一起吃掉了，
#: 导致整屏配色消失、plain() 出现裸 [38;2;...m、工具行文案粘连。
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1a\x1c-\x1f\x7f]")


def clean_text(s):
    """外部文本（工具输出/命令输出/历史记录）→ 清掉会破坏终端的控制字符。

    CRLF/CR → LF；Tab → 4 空格；其余 C0 控制符（除 ESC 与换行）删除。
    幂等：清洗过的文本再洗一次结果不变。
    """
    if not s or not isinstance(s, str):
        return s
    if "\r" in s:
        s = s.replace("\r\n", "\n").replace("\r", "\n")
    if "\t" in s:
        s = s.replace("\t", "    ")
    if _CTRL_RE.search(s):
        s = _CTRL_RE.sub("", s)
    return s


def _clean_frame_line(ln):
    """帧级兜底：任何一行里残留的控制字符都清掉（含 `\\r` / `\\t`）。

    `clean_text` 管住"文本进渲染层"的主路径；这一层管住漏网的：
    对话框标题、toast、侧栏、外部命令输出视图等。
    """
    if not ln:
        return ln
    if "\r" in ln:
        ln = ln.replace("\r", "")
    if "\t" in ln:
        ln = ln.replace("\t", "    ")
    if _CTRL_RE.search(ln):
        ln = _CTRL_RE.sub("", ln)
    # [2026-10-26 第六刀] 编码兜底表与实现迁到 ui_spec（字形/编码契约），
    # 本文件只保留帧出口这一处调用。
    return U.enc_fix(ln)


#: 帧内允许的转义：SGR（自身配色）。
#: OSC8 不能只靠一条正则放行 —— 它是有状态序列，必须**成对**，见 balance_osc8。
_ALLOWED_ESC = re.compile(r"\x1b\[[0-9;]*m")

#: 一条 OSC 8 超链接：开 = 带 URI，闭 = URI 为空（同一行内必须配对）。
_OSC8_SEQ = re.compile(r"\x1b\]8;;([^\x07\x1b]*)(?:\x07|\x1b\\)")


def _osc8_uri_ok(uri):
    u = str(uri or "").strip().lower()
    return u.startswith("http://") or u.startswith("https://")


def balance_osc8(line, on_keep=None):
    """只保留**成对**（开+闭都在本行）且 URI 是 http(s) 的 OSC 8。

    [2026-10-31 用户反馈「整屏横虚线」· 根因]
    终端把 OSC 8 当**有状态**序列：只发「开」不发「闭」，之后写进终端的每个
    字符都会被当成链接文字 —— Windows Terminal 会给链接画下划线，于是整屏
    每一行底下都多出一条横线（截图里正是「横虚线」铺满全屏）。

    旧白名单正则只认「带 https?:// 的开」，闭合序列 `\\x1b]8;;\\x1b\\\\`
    （URI 为空）不匹配：于是**开被保留、闭被删掉**，既把终端留在链接态，
    又在正文里留下 `]8;;\\` 这种残字。这里改成按行配对：

      · 开 + 闭都在本行 且 URI 是 http(s) -> 保留（可点击链接）
      · 落单的开 / 落单的闭 / 非 http(s) 的链接 -> 连同 ESC 整段删掉

    ``on_keep(seq)`` 用于让调用方把保留的序列换成占位符（默认原样返回）。
    """
    if not line or "\x1b]8;;" not in line:
        return line
    seqs = list(_OSC8_SEQ.finditer(line))
    if not seqs:
        return line
    keep = set()
    pend = None
    for i, m in enumerate(seqs):
        if m.group(1):                      # 开（带 URI）
            pend = i if _osc8_uri_ok(m.group(1)) else None
        elif pend is not None:              # 闭（URI 为空）-> 与本行最近的开配对
            keep.add(pend)
            keep.add(i)
            pend = None
    if len(keep) == len(seqs) and on_keep is None:
        return line                         # 全部成对且无需占位：原样返回
    out, last = [], 0
    for i, m in enumerate(seqs):
        out.append(line[last:m.start()])
        if i in keep:
            out.append(on_keep(m.group(0)) if on_keep else m.group(0))
        last = m.end()
    out.append(line[last:])
    return "".join(out)


def _strip_foreign_esc(ln):
    """帧级出口白名单：只留 SGR / 成对的 http(s)-OSC8，其余 ESC 一律删掉。

    [2026-10-25 安全审计] 工具输出、历史回放、输入框正文里的裸 CSI/OSC
    （`\\x1b[2J` 清屏、`\\x1b]52;` 写剪贴板、`\\x1b[?25l` 藏光标）以前会
    被原样写进终端，既能让底部不可见，也能改剪贴板/伪造链接。
    `assistant` 正文走 body_render 已先洗过一次，其余入口靠这一层兜底。
    只有在行里真的出现 ESC 时才做正则，正常帧零开销。
    """
    if not ln or "\x1b" not in ln:
        return ln
    # 先把允许的序列占位，再删剩余 ESC，最后还原 —— 避免把自身配色也删掉。
    keep = []

    def _mark(seq):
        keep.append(seq)
        return "\x00%d\x01" % (len(keep) - 1)

    def _mark_match(mt):
        return _mark(mt.group(0))

    # 1) OSC8 单独做配对判定（落单的整段删掉，不留残字、不带状态）
    tmp = balance_osc8(ln, _mark)
    # 2) 其余只放行 SGR
    tmp = _ALLOWED_ESC.sub(_mark_match, tmp).replace("\x1b", "")
    for i, seq in enumerate(keep):
        tmp = tmp.replace("\x00%d\x01" % i, seq)
    return tmp


def _drop_escapes(s):
    """删掉外部文本里的 ESC 序列（CSI/OSC/两字节/裸 ESC），保留普通文本。

    [2026-10-25 安全审计] 与 `_strip_foreign_esc` 的分工：这一层在**入口**
    （工具输出/历史/输入框）把整段序列连同参数一起删掉，避免帧里留下
    `[2J` 这类残段；出口那层只做最后一道兜底。
    """
    if not s or "\x1b" not in s:
        return s
    out = []
    i, n = 0, len(s)
    while i < n:
        if s[i] != "\x1b":
            out.append(s[i])
            i += 1
            continue
        i += 1
        if i >= n:
            break
        nxt = s[i]
        if nxt == "[":                       # CSI：参数 + 终止字节(0x40-0x7e)
            i += 1
            while i < n and not ("@" <= s[i] <= "~"):
                i += 1
            i += 1
        elif nxt == "]":                     # OSC：到 BEL 或 ESC \
            i += 1
            while i < n and s[i] not in ("\x07", "\x1b"):
                i += 1
            if i < n and s[i] == "\x07":
                i += 1
            elif i + 1 < n and s[i] == "\x1b" and s[i + 1] == "\\":
                i += 2
        else:                                # 两字节序列 / 裸 ESC
            i += 1
    return "".join(out)


def clean_external(s):
    """外部文本入口：先按 `clean_text` 归一化控制符，再删掉 ESC 序列。"""
    return _drop_escapes(clean_text(s))
