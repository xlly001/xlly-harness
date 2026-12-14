# -*- coding: utf-8 -*-
"""按显示宽度折行（保留每一段的样式）。

从 ``cli.body_render`` 原样下沉（2026-11-09 按职责拆分，行为逐字节不变）。
"""
from __future__ import annotations

from .. import ui_spec as U
from .inline import _merge, _plain_spans


def wrap_spans(spans, width):
    """按显示宽度折行，返回若干行片段（保留每段的样式）。

    折行尽量交给 ``md_fix._soft_wrap``：它在标点/空格处断、避开行首标点、
    不把英文单词劈两半——比逐字符硬断好看得多。它只做「顺序切片」，
    所以切点可以精确映射回样式片段。
    """
    width = max(1, int(width))
    spans = _merge(list(spans))
    plain_text = _plain_spans(spans)
    if not plain_text:
        return [[]]
    if U.dw(plain_text) <= width:
        return [spans]
    rows_text = None
    try:
        from ..md_fix import _soft_wrap as _sw
        rows_text = _sw(plain_text, width)
    except Exception:
        rows_text = None
    if not rows_text:
        rows_text, cur = [], ""
        for ch in plain_text:
            if cur and U.dw(cur + ch) > width:
                rows_text.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            rows_text.append(cur)
    # 避头尾会把断点往前挪几列，行可能比请求宽度长 -> 逐行按可见宽度硬切兜底，
    # 保证「任何显示行都不超过终端列数」这条硬约束（栏框/表格才不会被顶歪）。
    fixed_rows = []
    for rt in rows_text:
        if U.dw(rt) > width:
            fixed_rows.extend(U.split_visible(rt, width))
        else:
            fixed_rows.append(rt)
    rows_text = fixed_rows
    flat = list(spans)
    pos = [0, 0]                       # (片段下标, 片段内偏移)

    def _take(k):
        got = []
        while k > 0 and pos[0] < len(flat):
            text, style, url = flat[pos[0]]
            off = pos[1]
            if off >= len(text):
                pos[0] += 1
                pos[1] = 0
                continue
            m = min(k, len(text) - off)
            got.append((text[off:off + m], style, url))
            k -= m
            pos[1] += m
            if pos[1] >= len(text):
                pos[0] += 1
                pos[1] = 0
        return _merge(got)

    rows = []
    total = 0
    for row_text in rows_text:
        total += len(row_text)
        rows.append(_take(len(row_text)))
    # 防御：软断行万一没吃完全部字符，把余下的并进最后一行，绝不吞内容
    if total < len(plain_text):
        rest = _take(len(plain_text) - total)
        if rest:
            if rows:
                rows[-1] = _merge(rows[-1] + rest)
            else:
                rows.append(rest)
    return rows or [[]]
