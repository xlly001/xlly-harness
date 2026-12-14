# -*- coding: utf-8 -*-
"""视口惰性排版（R136.103 / T710）。

不变量（本模块存在的唯一理由，因此写在第一段）
----------------------------------------------
    一帧的字节只由「视口覆盖的显示行内容 + 宽度」决定，与逻辑行总数无关。

形式化：设 ``full = measure(item_0, w) + measure(item_1, w) + …``（全量排版），则

    vp.visible(top, height).lines        == full[top : top + height]
    vp.visible_bottom(height).lines      == full[max(0, total - height) :]

两条都是**切片恒等**，不是「近似」：没有省略号、没有折叠提示、没有估算行高。
可见输出与全量排版逐字节相同，区别只在于「谁被排版过」。

这条不变量同时是护栏：任何以「少显示内容」换性能的改动都直接违约，必须先停下来
报，不许偷偷改可见口径。另有一条**前置用例**（`tests/tui_viewport_test.py` 的
`test_blockwise_equals_whole_body`）先证明「逐条 measure 拼接 == 整段
`render_text`」——口径不一致时，后面所有加速数字都不可信。

问题
----
冷帧成本是 O(全部正文)：`tui_msgview._msg_lines` 把每条消息**整段**排版成
显示行（Markdown 解析 + 逐行宽度归一 + 底色铺满），而一帧只取其中几十行。
10000 行正文的冷帧实测 p50 2870.77ms（`cli.tui_perf` 的 msgs-10000），
绝大部分时间花在视口之外的行上。

本模块给出一个与渲染层解耦的内存视图：把内容切成**逻辑条目**（一段、一行、
一个块……），只对 `top..top+height` 命中的条目调用 `measure()`，其余不排版；
已排版条目按稳定键缓存行内容与行高，滚动到任意位置都不重排已有缓存。

代价要写清（不是免费午餐）
--------------------------
· `top` 落在未测量的中段时，必须先测完它前面的条目才知道偏移量；冷索引上**直接
  跳到中部**仍是 O(top)，只是不再排版 top 之后的条目。这是**边缘路径**，不是
  滚动主路径：同屏内滚动与首屏都是 O(一屏)（实测 0.50ms / 5.27ms）。锚点
  （`anchor_stride`）让之后的邻近跳转变成 O(一屏)。
· `visible_bottom` 从尾部反向测量，**不需要知道总行数**，冷索引上就是 O(一屏)。
· 越界（`top >= total`）按 Python 切片语义返回空列表，不做隐式回夹。要「滚到底」
  用 `visible_bottom`；要判断越界先取 `total_lines()`（那是一次全量测量，O(N)）。

失效口径
--------
· 宽度或 `revision` 变化 → 全部行缓存与锚点失效（折行位置/内容变了）；
· 条目只允许**尾部追加/截断**：追加不改变已有前缀偏移，锚点保留；中途插入、
  替换必须 `reset()`，或把 `revision` 加一；
· 条目内容原地修改（条数不变）无法被察觉，同样靠 `revision`。

本模块：纯标准库、无平台特判、无用户可见文本（本轮无 i18n key 新增）、
不 import 渲染层（`measure` 由调用方注入，便于在不接线的前提下先行验证）。
"""
from __future__ import annotations

import hashlib
from bisect import bisect_right

__all__ = ["Frame", "LazyViewport", "frame_sha256", "full_layout"]


class Frame:
    """一次视口查询的结果（只读快照）。

    字段口径：
      · ``lines`` / ``owners``：逐行文本与逐行归属条目下标（等长）；
      · ``top``：本次结果第一行的绝对偏移；尾部查询在总行数未知时为 ``None``；
      · ``height``：请求的视口高度（结果可能更短：越界或被内容长度截断）；
      · ``total``：本次调用后已知的总行数，未知为 ``None``；
      · ``measured_items`` / ``measured_lines``：本次调用**新排版**的条目数/行数；
      · ``hits`` / ``misses``：本次调用命中/未命中的条目数。
    """

    __slots__ = ("lines", "owners", "top", "height", "total",
                 "measured_items", "measured_lines", "hits", "misses")

    def __init__(self, lines, owners, top, height, total,
                 measured_items=0, measured_lines=0, hits=0, misses=0):
        self.lines = lines
        self.owners = owners
        self.top = top
        self.height = height
        self.total = total
        self.measured_items = measured_items
        self.measured_lines = measured_lines
        self.hits = hits
        self.misses = misses

    def __len__(self):
        return len(self.lines)

    def __iter__(self):
        return iter(self.lines)

    def __repr__(self):
        return ("Frame(top=%r, height=%d, got=%d, total=%r, "
                "measured_items=%d, measured_lines=%d)"
                % (self.top, self.height, len(self.lines), self.total,
                   self.measured_items, self.measured_lines))


class _Entry:
    """一条已排版条目的缓存记录。"""

    __slots__ = ("sig", "item", "lines", "height", "by_id")

    def __init__(self, sig, item, lines, height, by_id):
        self.sig = sig
        self.item = item
        self.lines = lines
        self.height = height
        self.by_id = by_id


class LazyViewport:
    """逻辑条目序列 + 视口 top/height 的惰性排版视图。

    参数
    ----
    items : 支持 ``len()`` 与下标访问的序列（列表/元组/自定义容器）。
    measure : ``measure(item, width) -> 行序列``；必须**确定性**且只依赖
        条目内容与宽度（与全量排版用的是同一个函数，切片恒等才有意义）。
    key : 可选 ``key(item)``，返回可哈希的稳定键；缺省按内容哈希（可哈希对象）
        或 ``id(item)``（不可哈希对象）缓存。同一内容的重复条目会共用一份排版。
    width : 排版宽度，作为 ``measure`` 的第二个实参传入。
    revision : 内容版本号；条目原地变化时由调用方加一，触发整体失效。
    anchor_stride : 每多少个条目记一个前缀锚点（越大越省内存、跳转越慢）。
    """

    def __init__(self, items, measure, key=None, width=80, revision=0,
                 anchor_stride=64):
        if not callable(measure):
            raise TypeError("measure 必须可调用：measure(item, width) -> 行序列")
        try:
            n = len(items)
        except TypeError:
            raise TypeError("items 必须支持 len() 与下标访问") from None
        self.items = items
        self.measure = measure
        self._key = key
        self.width = int(width)
        self.revision = revision
        self._sig = (self.width, self.revision)
        self._stride = max(1, int(anchor_stride))
        self._cache = {}
        self._n = n
        self._anchor_idx = [0]
        self._anchor_off = [0]
        self._total = None
        self._cursor = 0
        self._hits = 0
        self._misses = 0
        self._measured = 0

    # ══════════════════════════════════════════════════
    # 结构 / 失效
    # ══════════════════════════════════════════════════
    def __len__(self):
        return len(self.items)

    def set_width(self, width):
        """换宽度：折行位置变了，全部缓存与锚点失效。"""
        width = int(width)
        if width != self.width:
            self.width = width
            self._invalidate()

    def set_revision(self, revision):
        """内容版本变化（原地改条目）：全部缓存与锚点失效。"""
        if revision != self.revision:
            self.revision = revision
            self._invalidate()

    def reset(self):
        """清空全部缓存、锚点、总行数与游标（统计计数一并归零）。"""
        self._cache.clear()
        self._anchor_idx = [0]
        self._anchor_off = [0]
        self._total = None
        self._n = len(self.items)
        self._cursor = 0
        self._hits = 0
        self._misses = 0
        self._measured = 0

    def _invalidate(self):
        self._sig = (self.width, self.revision)
        self._cache.clear()
        self._anchor_idx = [0]
        self._anchor_off = [0]
        self._total = None

    def _sync(self):
        """条目数变化检测：尾部追加保留锚点，缩短丢弃越界锚点。"""
        n = len(self.items)
        if n == self._n:
            return n
        old = self._n
        self._n = n
        # 条数一变，总行数必然不再可信（追加也会变长），必须重算。
        self._total = None
        if n < old:
            keep = 0
            for i, idx in enumerate(self._anchor_idx):
                if idx > n:
                    break
                keep = i + 1
            del self._anchor_idx[keep:]
            del self._anchor_off[keep:]
        self._maybe_prune(n)
        return n

    def _maybe_prune(self, n):
        """缓存条目过多时剪掉已不在序列里的键（只在结构变化后调用）。"""
        if len(self._cache) <= max(64, n * 2):
            return
        alive = set()
        for i in range(n):
            alive.add(self._key_tuple(self.items[i]))
        for k in [k for k in self._cache if k not in alive]:
            del self._cache[k]

    # ══════════════════════════════════════════════════
    # 条目排版（唯一进入 measure 的地方）
    # ══════════════════════════════════════════════════
    def _key_tuple(self, item):
        if self._key is not None:
            return ("k", self._key(item))
        try:
            hash(item)
        except TypeError:
            return ("id", id(item))
        return ("v", item)

    def _lines_of(self, i):
        item = self.items[i]
        k = self._key_tuple(item)
        ent = self._cache.get(k)
        if (ent is not None and ent.sig == self._sig
                and (k[0] != "id" or ent.item is item)):
            self._hits += 1
            return ent.lines
        self._misses += 1
        raw = self.measure(item, self.width)
        if isinstance(raw, str):
            raise TypeError("measure 必须返回行序列，不能返回单个字符串")
        lines = tuple(raw)
        self._cache[k] = _Entry(self._sig, item, lines, len(lines),
                                k[0] == "id")
        self._measured += len(lines)
        return lines

    def measure_item(self, i):
        """公开的单条目排版入口（命中缓存则零成本），返回行元组。"""
        n = self._sync()
        i = int(i)
        if i < 0:
            i += n
        if not 0 <= i < n:
            raise IndexError("条目下标越界：%d（共 %d 条）" % (i, n))
        return self._lines_of(i)

    # ══════════════════════════════════════════════════
    # 前缀锚点
    # ══════════════════════════════════════════════════
    def _anchor_add(self, idx, off):
        """记录「第 idx 条之前的绝对行偏移」；只按步长对齐落点。"""
        if idx % self._stride:
            return
        pos = bisect_right(self._anchor_idx, idx)
        if pos and self._anchor_idx[pos - 1] == idx:
            self._anchor_off[pos - 1] = off
            return
        self._anchor_idx.insert(pos, idx)
        self._anchor_off.insert(pos, off)

    def _anchor_for(self, top):
        """最大的「偏移 ≤ top」的锚点；没有则从 (0, 0) 起步。"""
        pos = bisect_right(self._anchor_off, top) - 1
        if pos < 0:
            return 0, 0
        return self._anchor_idx[pos], self._anchor_off[pos]

    # ══════════════════════════════════════════════════
    # 视口查询
    # ══════════════════════════════════════════════════
    def visible(self, top=0, height=30):
        """绝对偏移窗口：返回 ``full[top : top + height]``（逐字节恒等）。"""
        n = self._sync()
        height = max(0, int(height))
        top = max(0, int(top))
        h0, m0, l0 = self._hits, self._misses, self._measured
        out, owners = [], []
        total = self._total
        if height and n and (total is None or top < total):
            stop = top + height
            i, pos = self._anchor_for(top)
            while i < n and pos < stop:
                lines = self._lines_of(i)
                k = len(lines)
                if k and pos + k > top:
                    s = max(0, top - pos)
                    e = min(k, stop - pos)
                    out.extend(lines[s:e])
                    owners.extend([i] * (e - s))
                self._anchor_add(i, pos)
                pos += k
                i += 1
            if i >= n and self._total is None:
                self._total = pos
            total = self._total
        return Frame(out, owners, top, height, total,
                     measured_items=self._misses - m0,
                     measured_lines=self._measured - l0,
                     hits=self._hits - h0, misses=self._misses - m0)

    def visible_bottom(self, height=30):
        """尾部窗口：返回 ``full[max(0, total - height):]``，无需预知总行数。"""
        n = self._sync()
        height = max(0, int(height))
        h0, m0, l0 = self._hits, self._misses, self._measured
        out, owners = [], []
        if height and n:
            need = height
            acc = 0
            chunks = []
            i = n - 1
            while i >= 0 and need > 0:
                lines = self._lines_of(i)
                acc += len(lines)
                take = min(need, len(lines))
                if take:
                    chunks.append((i, lines, take))
                    need -= take
                i -= 1
            if i < 0 and self._total is None:
                self._total = acc
            for idx, lines, take in reversed(chunks):
                out.extend(lines[len(lines) - take:])
                owners.extend([idx] * take)
        total = self._total
        top = None if total is None else max(0, total - len(out))
        return Frame(out, owners, top, height, total,
                     measured_items=self._misses - m0,
                     measured_lines=self._measured - l0,
                     hits=self._hits - h0, misses=self._misses - m0)

    def total_lines(self):
        """全量行数（O(N) 全量排版；结果缓存）。越界判断/回夹由调用方自己做。"""
        n = self._sync()
        if self._total is None:
            pos = 0
            for i in range(n):
                self._anchor_add(i, pos)
                pos += len(self._lines_of(i))
            self._total = pos
        return self._total

    def scroll(self, delta, height=30):
        """相对滚动：``cursor += delta`` 后取窗口；回夹由调用方按 total 处理。"""
        self._cursor = max(0, int(self._cursor) + int(delta))
        return self.visible(self._cursor, height)

    # ══════════════════════════════════════════════════
    # 按需扩展（后台预排版可复用；不改变可见输出口径）
    # ══════════════════════════════════════════════════
    def extend_forward(self, min_lines=1):
        """从已知前缀尾部继续向后排版，直到新增 ≥ min_lines 行或到底。

        返回本次新排版的显示行数；到底时顺带确定总行数。
        """
        n = self._sync()
        need = max(1, int(min_lines))
        if self._total is not None:
            return 0
        i, pos = self._anchor_idx[-1], self._anchor_off[-1]
        got = 0
        while i < n and got < need:
            k = len(self._lines_of(i))
            self._anchor_add(i, pos)
            pos += k
            got += k
            i += 1
        if i >= n:
            self._total = pos
        return got

    def extend_backward(self, min_lines=1):
        """从尾部向前排版，直到覆盖 ≥ min_lines 行；返回新覆盖的显示行数。"""
        n = self._sync()
        need = max(1, int(min_lines))
        i = n - 1
        got = 0
        while i >= 0 and got < need:
            got += len(self._lines_of(i))
            i -= 1
        return got

    # ══════════════════════════════════════════════════
    # 诊断
    # ══════════════════════════════════════════════════
    def stats(self):
        """缓存规模与命中计数（基准/自检用；不做任何排版）。"""
        return {
            "items": len(self.items),
            "measured_items": len(self._cache),
            "measured_lines": sum(e.height for e in self._cache.values()),
            "total_lines": self._total,
            "anchors": len(self._anchor_idx),
            "hits": self._hits,
            "misses": self._misses,
            "width": self.width,
            "revision": self.revision,
        }


# ══════════════════════════════════════════════════════
# 对照与指纹（测试/基准共用；不参与渲染）
# ══════════════════════════════════════════════════════
def full_layout(items, measure, width=80):
    """全量排版（对照组）：按顺序把所有条目排成一张完整行表。"""
    out = []
    for item in items:
        out.extend(measure(item, int(width)))
    return out


def frame_sha256(lines):
    """一组显示行的 UTF-8 SHA-256（逐行 + 换行分隔，避免拼接歧义）。"""
    h = hashlib.sha256()
    for ln in lines:
        h.update(str(ln).encode("utf-8", "surrogatepass"))
        h.update(b"\n")
    return h.hexdigest()
