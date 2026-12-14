# -*- coding: utf-8 -*-
"""表格渲染 v2（R136.90 / T644–T648）。

为什么另起一个模块
------------------
旧实现 ``cli/render/tables.py`` 是 Markdown 管道表的排版器，``cli/tui_table_gfx.py``
是「把表格画成图」的图形分支；两者都不提供**调用方可以拿到的排版结果**
（列宽、可视窗口、分页边界），超宽时只能整体降级成键值对。用户反复报的
「表格渲染失败，实际没有渲染」根因就在这：调用方无法判断表格是被裁了、
被降级了，还是画歪了。

本模块把表格排版做成**可观测的纯函数**：

    render_table(headers, rows, width=80, ...) -> TableRender

``TableRender`` 同时给出 ``lines``（只读文本行）、``widths``（每列列宽）、
``table_width``（整表逻辑宽）、``scroll``（横向可视窗口）与 ``page``
（纵向分页边界）。调用方拿这些字段就能决定「画 / 滚动 / 翻页」，不用猜。

宽度事实源
----------
所有显示宽度一律委托 ``cli/widths.py``：

  · ``dw()``    —— CJK / 全角双列、组合字符零列、ANSI 零宽；
  · ``plain()`` —— 先剥掉零宽转义序列，避免把转义码当文字量宽。

本模块**不实现第二套宽度计算**。``widths.dw`` 自 [2026-11-10] 起已是
**逐字素簇**口径（ZWJ 连写、VS15/VS16、肤色修饰符、旗帜成对、keycap、
标签序列都在 ``dw`` 内部处理），因此本模块只做「文本切分」：``clusters()``
判定簇边界，``cluster_width()`` 一律返回 ``dw(簇)``。历史上这里曾把
VS16 / keycap 从簇里剥掉再量基字符，结果 ``❤️`` 被算成 1 列而终端占 2 列，
整行右移一格、框线错位——这是「表格画歪」而不是「没渲染」的典型静默故障。

列宽下限 = 该列最宽**不可分字素簇**的宽度
------------------------------------------
终端宽度不足时，列宽会被压缩；但压缩不能压到「一个汉字塞进 1 列格子」：
``wrap_cell`` 无法把 2 列宽的簇切成 1 列，物理行就会比列宽多 1 列，框线
整体右移——一张被撕开的半张表。因此布局把每列下限抬到该列最宽不可分簇
（``_measure_cell`` 与自然宽同一次扫描给出），再谈压缩 / 横向滚动。
显式 ``max_width`` 若小于该下限，会被抬到下限（塞不进去的字形没有第三种
画法）。最终 ``_block`` 仍有一道兜底裁剪，保证任何情况下单行宽度不变。

无表头表格
----------
``headers`` 为空而 ``rows`` 非空时，画「顶线 + 数据行 + 底线」，**不**凭空
造一行空表头与分隔线（空表头会让读者以为表头内容丢了）。

其它约定
--------
  · 零第三方依赖、纯标准库；
  · 用户可见文本走 i18n key（``table.v2.*``），10 语种齐全。本轮按批次
    约束不改 ``i18n.py`` / ``i18n_data/*``，因此在本模块内携带同构的
    10 语种表；键名与翻译清单同步登记在 ``outputs/I18N-KEYS.md``，
    后续批次可直接搬进全局底座；
  · 每一条输出行的显示宽度严格等于目标宽度（含横向滚动视口）；
    表格逻辑宽大于目标宽时**不静默截断**，而是在 ``scroll`` 里给出
    总宽 / 可视宽 / 偏移 / 最大偏移。

i18n 语义单位规则（R136.103 复核立）
------------------------------------
「10 语种齐全」只证明**有译文**，不证明**译对了**。单位是可枚举的语义维度：
同一 key 在不同语种里把 row 译成 column、把「条」译成「项」、把「页」译成
「屏」，都是「齐全但错」的静默故障——没有任何门禁会报红。

判定式（新增或修改任何用户可见 key 时逐条执行）：

  1. 这个 key 里有没有**可枚举的语义单位**？
     —— 行/列、条/项、页/屏、字符/字节、秒/毫秒 ……；
  2. 有 ⇒ 必须为 10 语种各配一份**单位词表**（正向词 + 反向禁词），并在
     测试里按方向断言；只断言「含行单位词」不够，还要断言「不含列单位词」；
  3. 没有 ⇒ 至少断言占位符集合完整、且**必现数字**不会被翻译吃掉。

本模块的分工（见 ``tests/tui_table_v2_test.py`` T19）：``page_hint`` /
``folded_hint`` 守**行**方向（不得出现列单位词），``scroll_hint`` 守**列**
方向（不得出现行单位词）。三类 key 各守一边；只守一个 key，等于给另外两个
留下「被改坏仍无人拦」的口子。

坐标语言约定：本模块全局固定 **行 = row、欄/列 = column**。zh-TW 不得再用
「列」表示 row——Excel 慣例的「欄=column、列=row」会与 ``scroll_hint`` 的
「欄」正面冲突，同一模块里并存两套坐标语言，用户跨帧建立词汇表时会错位。

冷帧成本（宽表爆炸）
--------------------
2000 行 × 30 列、``width=100`` 时，边框开销 ``3*30+1`` 占掉 91 列，宽度预算
只剩 9 列，而 30 列各自的最小宽之和是 30 —— 「怎么压都放不下」。旧策略此时
把每列压回 ``min_width``（默认 1），于是**每个单元格都按 1 列宽硬折**：一行
数据膨胀成几十条物理行；而且 ``_block`` 先把**整页每一行**都折好，再由
``slice_width`` 裁掉不可见列 —— 看不见的宽度也被完整折了一遍。实测
2000×30 冷帧 p50 10.8 s / 14,899 行 / 列宽 1-1。

现在两条闸门，缺一不可：

  · **列宽不塌缩**：压到各列 ``min_width`` 仍放不下时，保留自然宽（已按
    min/max 夹过）交给横向滚动，不把「横向溢出」翻译成「纵向爆炸」；
  · **单帧数据行上限**：未显式分页且本页数据行超过 ``_DEFAULT_MAX_ROWS``
    时只渲染前 N 行，底部追加 i18n 的「已折叠 M 行」提示。N 的取值依据
    见 ``_DEFAULT_MAX_ROWS`` 注释。N 是**防爆炸的量级上限**，不是「表格能
    显示多少行」的能力上限；只要 ``folded_rows > 0``，提示就必须出现且带
    折叠数——截断可以不解决，但不能不可见。未分页且调用方不传 ``page_size``
    时，折叠行在本模块内不可触达（出口在调用方或交互层）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from .widths import cluster_end
from .widths import dw as _dw
from .widths import plain as _plain

# ═══════════════════════════════════════════════════════════════════
# 一、国际化（本轮不改全局底座，本地同构 10 语种）
# ═══════════════════════════════════════════════════════════════════

#: 与 ``xlly_harness.i18n.LANGS`` 保持同一集合。
LANGUAGES: Tuple[str, ...] = (
    "zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW",
)

#: 用户可见文案。键名沿用全局 i18n 命名习惯，后续合并时零改名。
_L10N = {
    "table.v2.empty": {
        "zh": "（空表：没有可显示的行列）",
        "en": "(empty table: no rows or columns)",
        "ja": "（空の表：表示する行や列がありません）",
        "ko": "（빈 표: 표시할 행이나 열이 없습니다）",
        "es": "(tabla vacía: no hay filas ni columnas)",
        "fr": "(tableau vide : aucune ligne ni colonne)",
        "de": "(leere Tabelle: keine Zeilen oder Spalten)",
        "ru": "(пустая таблица: нет строк или столбцов)",
        "pt": "(tabela vazia: sem linhas ou colunas)",
        "zh-TW": "（空表：沒有可顯示的行列）",
    },
    "table.v2.scroll_hint": {
        "zh": "横向可滚动：总宽 {total} 列 / 可视 {visible} 列 / 当前偏移 {offset}（最大 {max_offset}）",
        "en": "Horizontally scrollable: total {total} cols / visible {visible} / offset {offset} (max {max_offset})",
        "ja": "横スクロール可：全体 {total} 桁 / 表示 {visible} 桁 / オフセット {offset}（最大 {max_offset}）",
        "ko": "가로 스크롤 가능: 전체 {total}칸 / 표시 {visible}칸 / 오프셋 {offset}(최대 {max_offset})",
        "es": "Desplazamiento horizontal: total {total} col. / visible {visible} / desplazamiento {offset} (máx. {max_offset})",
        "fr": "Défilement horizontal : total {total} col. / visible {visible} / décalage {offset} (max {max_offset})",
        "de": "Horizontal scrollbar: gesamt {total} Sp. / sichtbar {visible} / Versatz {offset} (max. {max_offset})",
        "ru": "Горизонтальная прокрутка: всего {total} стлб. / видно {visible} / смещение {offset} (макс. {max_offset})",
        "pt": "Rolagem horizontal: total {total} col. / visível {visible} / deslocamento {offset} (máx. {max_offset})",
        "zh-TW": "橫向可捲動：總寬 {total} 欄 / 可視 {visible} 欄 / 目前偏移 {offset}（最大 {max_offset}）",
    },
    "table.v2.page_hint": {
        "zh": "第 {page}/{pages} 页 · 共 {rows} 行 · 每页 {per_page} 行",
        "en": "Page {page}/{pages} · {rows} rows · {per_page} rows/page",
        "ja": "{page}/{pages} ページ · 全 {rows} 行 · 1 ページ {per_page} 行",
        "ko": "{page}/{pages} 페이지 · 총 {rows}행 · 페이지당 {per_page}행",
        "es": "Página {page}/{pages} · {rows} filas · {per_page} por página",
        "fr": "Page {page}/{pages} · {rows} lignes · {per_page} par page",
        "de": "Seite {page}/{pages} · {rows} Zeilen · {per_page} pro Seite",
        "ru": "Страница {page}/{pages} · всего {rows} строк · {per_page} на страницу",
        "pt": "Página {page}/{pages} · {rows} linhas · {per_page} por página",
        "zh-TW": "第 {page}/{pages} 頁 · 共 {rows} 行 · 每頁 {per_page} 行",
    },
    "table.v2.folded_hint": {
        "zh": "已折叠 {folded} 行未显示（每页最多 {limit} 行，全表 {total} 行）",
        "en": "{folded} rows folded (max {limit} rows/page, {total} total)",
        "ja": "{folded} 行を折りたたみました（1 ページ最大 {limit} 行、全体 {total} 行）",
        "ko": "{folded}개 행 접힘(페이지당 최대 {limit}행, 전체 {total}행)",
        "es": "{folded} filas plegadas (máx. {limit} por página, {total} en total)",
        "fr": "{folded} lignes repliées (max {limit} par page, {total} au total)",
        "de": "{folded} Zeilen eingeklappt (max. {limit}/Seite, {total} gesamt)",
        "ru": "Свёрнуто строк: {folded} (не более {limit} на страницу, всего {total})",
        "pt": "{folded} linhas recolhidas (máx. {limit} por página, {total} no total)",
        "zh-TW": "已折疊 {folded} 行未顯示（每頁最多 {limit} 行，全表 {total} 行）",
    },
}

#: 公开的 key 清单（测试与文档共用，避免手抄漏项）。
I18N_KEYS: Tuple[str, ...] = tuple(_L10N)


def _lang() -> str:
    """当前界面语言：复用全局底座，取不到时回落 ``zh``。"""
    try:
        from ..i18n import current
        code = current()
        if code in LANGUAGES:
            return code
    except Exception:                       # noqa: BLE001 - 读不到就按默认语种
        pass
    return "zh"


def message(key: str, lang: Optional[str] = None, **kw) -> str:
    """取本模块文案；缺 key / 缺语种时显式回落，不返回空串。"""
    item = _L10N.get(key)
    if item is None:
        return key
    code = lang or _lang()
    text = item.get(code) or item.get("zh") or key
    if kw:
        try:
            return text.format(**kw)
        except (KeyError, IndexError, ValueError):
            return text
    return text


# ═══════════════════════════════════════════════════════════════════
# 二、字素簇分组 + 显示宽度（切分委托 widths.cluster_end，宽度委托 widths.dw）
# ═══════════════════════════════════════════════════════════════════


def clusters(text: str) -> List[str]:
    """按字素簇切分（委托 ``widths.cluster_end``）。

    [2026-11-10 收敛] 这里原来自带一份 UAX #29 实用子集（RI 成对 / ZWJ /
    VS15·VS16 / 肤色 / keycap / tag / 组合符）。那份实现与 ``widths`` 的
    簇边界是**两套规则**：``widths`` 补了新的边界（或修了某类簇）时，表格
    切分不会跟着变，于是同一个字符串在「表格单元格」与「折行/截断」两条
    路径上被切成不同的簇。现在逐簇调 ``cluster_end``，签名与返回值不变。

    这仍是「切分」，不是第二套宽度表：宽度一律由调用方交给 ``dw``。
    """
    s = str(text)
    out: List[str] = []
    i = 0
    while i < len(s):
        j = cluster_end(s, i)
        out.append(s[i:j])
        i = j
    return out


def cluster_width(cluster: str) -> int:
    """一个字素簇的显示宽度；唯一事实源是 ``widths.dw``。

    [2026-11-10 修] 旧实现把 ZWJ / 变体选择符 / 肤色修饰符 / 标签字符从簇里
    剥掉，再量剩下的「基字符」。``dw`` 升级为逐簇口径后，这套剥离就变成了
    第二套宽度表：``❤️``（U+2764 + VS16）剥掉 VS16 只剩 ``❤`` = 1 列，而
    终端按 2 列渲染；含该单元格的行比其它行短一列，后面的 ``│`` 全部左移。
    现在整簇交给 ``dw``，切分与量宽彻底分离。
    """
    return _dw(str(cluster)) if cluster else 0


#: 宽度恒为 1 的常见字符：ASCII 可打印区 + 制表符框线区（U+2500..U+257F）。
#: 命中时可以按码位直接计宽 / 切分，跳过逐簇判定；CJK、emoji、组合符、
#: ZWJ 序列一律不命中，走 ``clusters`` 慢路径。
_NARROW_RE = re.compile(r"[\x20-\x7e\u2500-\u257f]*")


def _narrow(s: str) -> bool:
    """纯 ASCII 可打印、或「ASCII + 框线」：宽度恒等于码位数（快路径判定）。"""
    return (s.isascii() and s.isprintable()) or _NARROW_RE.fullmatch(s) is not None


def display_width(text: str) -> int:
    """字符串的终端显示宽度（字素簇口径）。

    纯 ASCII 可打印文本或「ASCII + 框线」文本没有组合符 / 宽字符 / ZWJ，
    宽度恒等于码位数，直接返回 ``len``；表格里绝大多数行都走这条快路径
    （逐簇判定在 2000×30 的列宽扫描上是头号热点）。
    """
    s = str(text)
    if _narrow(s):
        return len(s)
    return sum(cluster_width(c) for c in clusters(s))


def _measure_cell(text: object) -> Tuple[int, int]:
    """单元格 -> ``(自然宽, 最宽不可分字素簇宽)``，一次扫描给出两个值。

    自然宽用于「按最宽内容对齐」；簇宽用于列宽下限——列宽小于它时
    ``wrap_cell`` 切不开那个簇，物理行就会比列宽宽，整张表被撕开。
    """
    natural = widest = 0
    for seg in _clean(text).split("\n"):
        w = display_width(seg)
        if w > natural:
            natural = w
        if _narrow(seg):
            if seg and widest < 1:
                widest = 1
            continue
        for cl in clusters(seg):
            cw = cluster_width(cl)
            if cw > widest:
                widest = cw
    return natural, widest


def _clean(text: object) -> str:
    """单元格净化：剥零宽转义序列、统一换行、制表符展开、去 C0 控制符。

    单行可打印文本原样返回（不重新拼接字符串）；多行、制表符或控制符
    才走完整清洗。``_clean`` 在列宽扫描 / 对齐解析 / 折行里各调一次，
    宽表下一张 2000×30 的表就是 18 万次调用。
    """
    s = _plain(str(text))
    if not s:
        return ""
    if "\r" not in s and "\t" not in s and s.isprintable():
        return s
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("\t", "    ")
    return "".join(ch for ch in s if ch == "\n" or ord(ch) >= 32)


def pad_to(text: str, width: int, align: str = "left") -> str:
    """按显示宽度补齐到 ``width``（超宽不截断，交给调用方决定）。"""
    gap = max(0, int(width) - display_width(text))
    if gap <= 0:
        return text
    if align == "right":
        return " " * gap + text
    if align == "center":
        left = gap // 2
        return " " * left + text + " " * (gap - left)
    return text + " " * gap


def slice_width(text: str, start: int, stop: int) -> str:
    """按显示列切出 ``[start, stop)`` 视口，宽度精确等于 ``stop-start``。

    落在视口边缘的字素簇不拆分（半个汉字无法显示）：用等宽空格占位，
    保证视口宽度恒定、后续帧不会左右抖。
    """
    start, stop = int(start), int(stop)
    width = max(0, stop - start)
    if width <= 0:
        return ""
    s = str(text)
    if start >= 0 and _narrow(s):
        # 宽度 == 码位数（ASCII 可打印 / 框线），直接按字符切并补齐（快路径）
        return s[start:stop].ljust(width)
    out: List[str] = []
    pos = 0
    for cl in clusters(s):
        cw = cluster_width(cl)
        nxt = pos + cw
        if nxt <= start:
            pos = nxt
            continue
        if pos >= stop:
            break
        if pos < start or nxt > stop:
            out.append(" " * (min(nxt, stop) - max(pos, start)))
        else:
            out.append(cl)
        pos = nxt
    return pad_to("".join(out), width)


# ═══════════════════════════════════════════════════════════════════
# 三、单元格折行（英文按词、CJK 按字符）
# ═══════════════════════════════════════════════════════════════════


def _units(text: str) -> List[str]:
    """把一段文字切成折行单元：拉丁词成组，宽字符逐字，空白成断点。"""
    units: List[str] = []
    buf: List[str] = []

    def flush() -> None:
        if buf:
            units.append("".join(buf))
            del buf[:]

    # ASCII 可打印文本不含宽字符 / 组合符，按空格切词即可，语义与慢路径
    # 完全一致（每个空格单独成一个断点单元）。逐簇判定要慢 5–10 倍。
    if _narrow(text):
        for ch in text:
            if ch == " ":
                flush()
                units.append(" ")
            else:
                buf.append(ch)
        flush()
        return units

    for cl in clusters(text):
        if cl.isspace():
            flush()
            units.append(" ")
        elif cluster_width(cl) >= 2:
            flush()
            units.append(cl)
        else:
            buf.append(cl)
    flush()
    return units


def _hard_split(unit: str, width: int) -> List[str]:
    """把超宽单元按显示宽度硬切（只用于单词本身比列还宽的情况）。"""
    out: List[str] = []
    cur, cur_w = "", 0
    for cl in clusters(unit):
        cw = cluster_width(cl)
        if cur and cur_w + cw > width:
            out.append(cur)
            cur, cur_w = "", 0
        cur += cl
        cur_w += cw
    if cur:
        out.append(cur)
    return out or [""]


def _wrap_paragraph(par: str, width: int) -> List[str]:
    """单个自然段的贪心折行。"""
    lines: List[str] = []
    cur, cur_w = "", 0
    for unit in _units(par):
        if unit == " ":
            if cur and cur_w + 1 <= width:
                cur += " "
                cur_w += 1
            continue
        uw = display_width(unit)
        if uw > width:
            if cur.strip():
                lines.append(cur.rstrip())
            cur, cur_w = "", 0
            parts = _hard_split(unit, width)
            lines.extend(parts[:-1])
            cur = parts[-1]
            cur_w = display_width(cur)
            continue
        if cur_w + uw > width:
            lines.append(cur.rstrip())
            cur, cur_w = unit, uw
        else:
            cur += unit
            cur_w += uw
    if cur.strip():
        lines.append(cur.rstrip())
    return lines or [""]


def wrap_cell(text: object, width: int) -> List[str]:
    """单元格 -> 若干行（每行显示宽度 ≤ width，不丢字）。"""
    width = max(1, int(width))
    out: List[str] = []
    for par in _clean(text).split("\n"):
        out.extend(_wrap_paragraph(par, width))
    return out or [""]


# ═══════════════════════════════════════════════════════════════════
# 四、列声明与渲染结果
# ═══════════════════════════════════════════════════════════════════

_ALIGNS = ("auto", "left", "center", "right")


@dataclass(frozen=True)
class Column:
    """一列的排版约束。``auto`` 对数字列自动右对齐。"""

    align: str = "auto"
    min_width: int = 1
    max_width: Optional[int] = None
    weight: float = 1.0

    def __post_init__(self) -> None:
        if self.align not in _ALIGNS:
            raise ValueError("align 必须是 %r 之一，收到 %r"
                             % (_ALIGNS, self.align))
        if int(self.min_width) < 1:
            raise ValueError("min_width 至少为 1，收到 %r" % (self.min_width,))
        if self.max_width is not None and int(self.max_width) < int(self.min_width):
            raise ValueError("max_width(%r) 不得小于 min_width(%r)"
                             % (self.max_width, self.min_width))
        if float(self.weight) <= 0:
            raise ValueError("weight 必须为正数，收到 %r" % (self.weight,))


@dataclass(frozen=True)
class ScrollInfo:
    """横向可视窗口。``total > visible`` 时表格可滚动。"""

    total_width: int
    visible_width: int
    offset: int
    max_offset: int

    @property
    def scrollable(self) -> bool:
        return self.max_offset > 0


@dataclass(frozen=True)
class PageInfo:
    """纵向分页边界。``last_row`` 为半开区间右端（0 基）。"""

    total_rows: int
    rows_per_page: int
    page_count: int
    page_index: int
    first_row: int
    last_row: int

    @property
    def paged(self) -> bool:
        return self.page_count > 1


@dataclass(frozen=True)
class TableRender:
    """一次排版结果；``lines`` 的每一行显示宽度都等于 ``target_width``。

    ``page`` 描述**逻辑**分页边界，不受单帧折叠影响；``folded_rows`` 是
    本帧因 ``max_rows`` 上限而未渲染的数据行数，``shown_rows`` 才是真正
    画进 ``lines`` 的行数。

    ``truncated_cells`` / ``truncated_chars`` 记录兜底裁剪：前者是被截断的
    物理单元格数，后者是丢弃的码点数。二者非 0 时框线里必然出现 ``…``——
    调用方据此可以报警，而不是把「删到宽度对得上」当成排版成功。
    """

    lines: Tuple[str, ...]
    widths: Tuple[int, ...]
    table_width: int
    target_width: int
    scroll: ScrollInfo
    page: PageInfo
    border: str
    folded_rows: int = 0
    truncated_cells: int = 0
    truncated_chars: int = 0

    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def columns(self) -> int:
        return len(self.widths)

    @property
    def shown_rows(self) -> int:
        """本帧实际渲染的数据行数（分页边界 - 折叠行数）。"""
        return max(0, (self.page.last_row - self.page.first_row)
                   - self.folded_rows)


# ═══════════════════════════════════════════════════════════════════
# 五、边框字形
# ═══════════════════════════════════════════════════════════════════

_BORDERS = {
    "ascii": {
        "tl": "+", "tm": "+", "tr": "+",
        "ml": "+", "mm": "+", "mr": "+",
        "bl": "+", "bm": "+", "br": "+",
        "h": "-", "v": "|",
    },
    "unicode": {
        "tl": "┌", "tm": "┬", "tr": "┐",
        "ml": "├", "mm": "┼", "mr": "┤",
        "bl": "└", "bm": "┴", "br": "┘",
        "h": "─", "v": "│",
    },
    "none": None,
}


def _overhead(ncol: int, border: str) -> int:
    """边框与单元格内边距占掉的列数。"""
    if border == "none":
        return 2 * max(0, ncol - 1)
    return 3 * ncol + 1


def _rule(widths: Sequence[int], chars: dict, where: str) -> str:
    """横线：``where`` 取 ``top`` / ``mid`` / ``bottom`` 决定左中右字形。"""
    fill = chars["h"]
    join = chars[{"top": "tm", "mid": "mm", "bottom": "bm"}[where]]
    left = chars[{"top": "tl", "mid": "ml", "bottom": "bl"}[where]]
    right = chars[{"top": "tr", "mid": "mr", "bottom": "br"}[where]]
    return left + join.join(fill * (w + 2) for w in widths) + right


def _cell_line(cells: Sequence[str], chars: Optional[dict]) -> str:
    """把已补齐的单元格拼成一行（含边框或列间距）。"""
    if chars is None:
        return "  ".join(cells)
    return chars["v"] + chars["v"].join(" " + c + " " for c in cells) + chars["v"]


# ═══════════════════════════════════════════════════════════════════
# 六、列宽求解
# ═══════════════════════════════════════════════════════════════════


_NUM_RE = re.compile(r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?$")


def _is_number(cell: object) -> bool:
    s = _clean(cell).strip()
    if not s:
        return False
    # 数字首字符只可能是 + - . 或数字；先用 O(1) 判断挡掉文本单元格，
    # 宽表里 6 万次正则匹配就只剩数字列的那一小撮。
    if s[0] not in "+-.0123456789":
        return False
    return bool(_NUM_RE.match(s))


def _grow(widths: List[int], maxs: List[Optional[int]],
          weights: List[float], extra: int) -> List[int]:
    """把剩余空间按权重分给各列（不超过 ``max_width``）。

    余量只取一次快照再按权重拆分，剩余零头按「小数部分大 -> 下标小」
    补位；不能每加一列就重新按剩余量算份额，否则先分到的列会越吃越多
    （实测同权重两列 10 列余量会分歪成 8/5 而不是 6/7）。
    """
    w = list(widths)
    n = len(w)
    want = int(extra)
    while want > 0:
        cand = [i for i in range(n) if maxs[i] is None or w[i] < maxs[i]]
        if not cand:
            break
        total_w = sum(weights[i] for i in cand) or 1.0
        frac, gave = [], 0
        for i in cand:
            exact = want * weights[i] / total_w
            room = want if maxs[i] is None else min(want, maxs[i] - w[i])
            give = min(int(exact), room)
            w[i] += give
            gave += give
            frac.append((exact - int(exact), i, room - give))
        want -= gave
        if want > 0:                        # 零头逐列补 1（受 max 约束）
            for _f, i, room in sorted(frac, key=lambda t: (-t[0], t[1])):
                if want <= 0:
                    break
                if room > 0:
                    w[i] += 1
                    want -= 1
    return w


def _shrink(widths: List[int], mins: List[int], weights: List[float],
            over: int) -> List[int]:
    """按「可压缩空间 × 权重」等比收缩，结果精确减少 ``over`` 列。"""
    n = len(widths)
    slack = [widths[i] - mins[i] for i in range(n)]
    total = sum(slack)
    if total <= 0 or over >= total:
        return list(mins)
    keys = [slack[i] * weights[i] for i in range(n)]
    key_sum = sum(keys) or 1.0
    cut = [min(slack[i], int(over * keys[i] / key_sum)) for i in range(n)]
    rest = over - sum(cut)
    while rest > 0:
        idx = max(range(n), key=lambda i: (slack[i] - cut[i], -i))
        if slack[idx] - cut[idx] <= 0:
            break
        cut[idx] += 1
        rest -= 1
    return [widths[i] - cut[i] for i in range(n)]


def _layout(naturals: Sequence[int], cols: Sequence[Column], ncol: int,
            border: str, target: int, expand: bool,
            glyph_mins: Optional[Sequence[int]] = None
            ) -> Tuple[List[int], bool]:
    """列宽求解：内容宽 -> min/max 约束 -> 余量分配 / 等比收缩。

    ``glyph_mins`` 是每列最宽不可分字素簇的宽度（见 ``_measure_cell``），
    作为列宽的**硬下限**：窄到放不下一个汉字的格子必然撕框，宁可让整表
    横向溢出。显式 ``max_width`` 小于该下限时被抬到下限——2 列宽的字形
    没有塞进 1 列格子的画法。

    返回 ``(widths, fits)``；``fits=False`` 表示压到每列最小宽仍超宽，
    调用方应给出横向滚动窗口而不是静默截断。
    """
    overhead = _overhead(ncol, border)
    budget = target - overhead
    glyph = list(glyph_mins) if glyph_mins is not None else [0] * ncol
    mins = [max(int(c.min_width), int(glyph[i]) if i < len(glyph) else 0)
            for i, c in enumerate(cols)]
    maxs = [None if c.max_width is None else max(int(c.max_width), mins[i])
            for i, c in enumerate(cols)]
    weights = [float(c.weight) for c in cols]
    base = []
    for i in range(ncol):
        w = naturals[i]
        w = max(w, mins[i])
        if maxs[i] is not None:
            w = min(w, maxs[i])
        base.append(w)
    if sum(base) <= budget:
        if expand and sum(base) < budget:
            base = _grow(base, maxs, weights, budget - sum(base))
        return base, True
    if sum(mins) > budget:
        # 压到每列最小宽仍放不下：保留自然宽（已按 min/max 夹过）交给横向
        # 滚动。绝不能退化成「每列 min_width 列宽」——默认 min_width=1 时
        # 那会把每个单元格按 1 列硬折，一次横向溢出被翻译成一次纵向爆炸
        # （2000×30 实测 14,899 行 / 列宽 1-1 / 冷帧 10.8 s）。
        return base, False
    return _shrink(base, mins, weights, sum(base) - budget), True


# ═══════════════════════════════════════════════════════════════════
# 七、排版主流程
# ═══════════════════════════════════════════════════════════════════


def _norm_columns(columns: Optional[Sequence[Column]], ncol: int) -> List[Column]:
    if columns is None:
        return [Column() for _ in range(ncol)]
    out = list(columns)
    while len(out) < ncol:
        out.append(Column())
    return out[:ncol]


def _resolve_aligns(cols: Sequence[Column], rows: Sequence[Sequence[str]]
                    ) -> List[str]:
    """解析 ``auto``：整列（非空单元格）都能读成数字时右对齐。"""
    out: List[str] = []
    for i, col in enumerate(cols):
        if col.align != "auto":
            out.append(col.align)
            continue
        numeric = False
        for r in rows:
            if i >= len(r):
                continue
            value = _clean(r[i]).strip()
            if not value:
                continue
            if not _is_number(value):
                # 文本列在第一个非空单元格就否定，宽表里不必扫完整列
                numeric = False
                break
            numeric = True
        out.append("right" if numeric else "left")
    return out


def _truncate_cell(text: str, width: int) -> Tuple[str, int]:
    """把超宽单元格按字素簇截到 ``width``，末尾留可见的 ``…``。

    返回 ``(截断后文本, 丢弃的码点数)``；未超宽时原样返回 ``(text, 0)``。

    两条硬约束（[2026-11-10] 裁决第 2 点）：
      · 保留部分**恒为原串前缀**——整簇取舍，绝不从中间抠字；
      · 截断必须有 ``…`` 标记并计数，不许「删到宽度对得上」冒充等宽。
    """
    width = max(1, int(width))
    if display_width(text) <= width:
        return text, 0
    budget = max(0, width - display_width("…"))
    keep: List[str] = []
    used = 0
    for cl in clusters(text):
        cw = cluster_width(cl)
        if used + cw > budget:
            break
        keep.append(cl)
        used += cw
    kept = "".join(keep)
    return kept + "…", max(1, len(text) - len(kept))


def _block(cells: Sequence[str], widths: Sequence[int],
           aligns: Sequence[str], chars: Optional[dict]
           ) -> Tuple[List[str], int, int]:
    """一行逻辑数据 -> 若干物理行（单元格内折行后逐行对齐）。

    返回 ``(物理行, 被截断的物理单元格数, 被截断的码点数)``。兜底截断只在
    「单个字素簇宽过列宽」时命中（例如调用方给出自相矛盾的列约束）；它按簇
    截断、留 ``…``、可计数，绝不静默丢字——否则「行宽恒等于列宽之和」就
    可以靠删内容达成，宽度断言全绿而正文已经没了。
    """
    per = [wrap_cell(cells[i], widths[i]) for i in range(len(widths))]
    height = max(len(p) for p in per) if per else 1
    out: List[str] = []
    clipped_cells = clipped_chars = 0
    for k in range(height):
        padded = []
        for i in range(len(widths)):
            seg = per[i][k] if k < len(per[i]) else ""
            seg, dropped = _truncate_cell(seg, widths[i])
            if dropped:
                clipped_cells += 1
                clipped_chars += dropped
            seg = pad_to(seg, widths[i], aligns[i])
            padded.append(seg)
        out.append(_cell_line(padded, chars))
    return out, clipped_cells, clipped_chars


def _empty_render(target: int, border: str) -> TableRender:
    line = pad_to(message("table.v2.empty"), target)
    return TableRender(
        lines=(line,), widths=(), table_width=0, target_width=target,
        scroll=ScrollInfo(0, 0, 0, 0),
        page=PageInfo(0, 0, 1, 0, 0, 0), border=border)


def _page_bounds(total: int, page_size: Optional[int], index: int
                 ) -> Tuple[int, int, int, int, int]:
    """返回 ``(per_page, page_count, page_index, first, last)``。"""
    if not total:
        return 0, 1, 0, 0, 0
    per = total if page_size is None else max(1, int(page_size))
    pages = (total + per - 1) // per
    idx = max(0, min(int(index), pages - 1))
    return per, pages, idx, idx * per, min(total, (idx + 1) * per)


#: 未显式分页时的单帧数据行上限（``max_rows=None`` 可关闭）。
#:
#: 取值依据：
#:   1. 现实终端的可视行数常见上限约 100 行；取 2 倍（200）作为上下文余量，
#:      保证「一屏能看到的行」永远落在渲染窗口内——折叠不会藏掉本可上屏
#:      的内容；
#:   2. 超过 200 行的表本就该由调用方用 ``page_size`` 分页导航；让一帧画完
#:      整张表既没有显示价值，又要把不可见部分全量排版；
#:   3. 200 行 × 30 列的成本用 ``scripts/bench_tui_table_v2.py`` 复算，远低于
#:      一帧 100 ms 的预算（具体数字随机器变化，不在代码里钉死）。
#:
#: 口径：这是**防爆炸的量级上限**，不是「表格能显示多少行」的能力上限。不要拿它
#: 当「表格最多支持 200 行」去做产品或接口判断——真实能力由 ``page_size`` 分页
#: 决定，分页可翻到任意一行；本常量只约束「一帧最多画多少行」。
_DEFAULT_MAX_ROWS = 200


def _measure_widths(head: Sequence[str], has_head: bool,
                    layout_rows: Sequence[Sequence[str]],
                    cols: Sequence[Column], ncol: int, border: str,
                    target: int, expand: bool) -> Tuple[List[int], int]:
    """扫列宽；返回 ``(各列显示宽, 表格总宽)``。

    同时量「自然宽」与「最宽不可分字素簇宽」：后者作为硬下限交给
    :func:`_layout`，防止汉字/emoji 被压到 1 列后劈成半个字形。
    """
    naturals, glyph_mins = [], []
    for i in range(ncol):
        cells = ([head[i]] if has_head else []) + [r[i] for r in layout_rows]
        nat = glyph = 0
        for c in cells:
            n, g = _measure_cell(c)
            if n > nat:
                nat = n
            if g > glyph:
                glyph = g
        naturals.append(nat)
        glyph_mins.append(glyph)
    widths, _fits = _layout(naturals, cols, ncol, border, target, expand,
                            glyph_mins)
    return widths, sum(widths) + _overhead(ncol, border)


def _compose_blocks(head: Sequence[str], has_head: bool,
                    page_rows: Sequence[Sequence[str]],
                    widths: Sequence[int], aligns: Sequence[str],
                    chars: Optional[dict]) -> Tuple[List[str], int, int]:
    """按行序拼出上/中/下框线、表头与数据行。

    返回 ``(物理行, 被截断的物理单元格数, 被截断的码点数)``——裁剪计数
    一路带回 :class:`TableRender`，调用方不必靠肉眼找 ``…``。
    """
    out: List[str] = []
    trunc_cells = trunc_chars = 0
    if chars is not None:
        out.append(_rule(widths, chars, "top"))
    if has_head:
        block, tc, tch = _block(head, widths, aligns, chars)
        out.extend(block)
        trunc_cells += tc
        trunc_chars += tch
        if chars is not None:
            out.append(_rule(widths, chars, "mid"))
    for r in page_rows:
        block, tc, tch = _block(r, widths, aligns, chars)
        out.extend(block)
        trunc_cells += tc
        trunc_chars += tch
    if chars is not None:
        out.append(_rule(widths, chars, "bottom"))
    return out, trunc_cells, trunc_chars


def render_table(
    headers: Sequence[str] = (),
    rows: Sequence[Sequence[str]] = (),
    *,
    width: int = 80,
    border: str = "unicode",
    columns: Optional[Sequence[Column]] = None,
    expand: bool = True,
    page_size: Optional[int] = None,
    page_index: int = 0,
    scroll_offset: int = 0,
    footer: bool = False,
    max_rows: Optional[int] = _DEFAULT_MAX_ROWS,
) -> TableRender:
    """把二维文本排版成等宽表格。

    参数
    ----
    width       : 目标显示宽度；每条输出行严格等于该宽度（滚动视口同宽）。
    border      : ``ascii`` / ``unicode`` / ``none``。
    columns     : 每列的 :class:`Column` 约束；缺省全 ``Column()``。
    expand      : 表格比目标窄时是否把余量按权重分给各列。
    page_size   : 每页逻辑行数；``None`` 不分页。
    page_index  : 0 基页码，越界自动夹到 ``[0, page_count-1]``。
    scroll_offset: 横向视口偏移，越界自动夹到 ``[0, max_offset]``。
    footer      : 是否追加滚动 / 分页提示行（i18n ``table.v2.*``）。
    max_rows    : 未显式分页时的单帧数据行上限，默认 ``_DEFAULT_MAX_ROWS``。
                  这是**防爆炸的量级上限**，不是显示能力上限；``None`` 关闭上限
                  （调用方确实需要整表文本时使用）。``folded_rows > 0`` 时**必然**
                  追加 i18n ``table.v2.folded_hint``，文案带折叠数 / 上限 / 总数，
                  不得降级成「共 N 行」这类看不出截断的说法。
                  已知限制：未分页且调用方不传 ``page_size`` 时，折叠行在本模块内
                  不可触达（出口是调用方传 ``page_size``，或交互层挂 PgDn）。
    """
    if border not in _BORDERS:
        raise ValueError("border 必须是 %r 之一，收到 %r"
                         % (sorted(_BORDERS), border))
    target = max(1, int(width))
    chars = _BORDERS[border]
    body = [list(r) for r in rows]
    head = list(headers or ())
    ncol = max([len(head)] + [len(r) for r in body] or [0])
    if ncol == 0:
        return _empty_render(target, border)

    has_head = bool(head)
    if has_head:
        head = head + [""] * (ncol - len(head))
    body = [r + [""] * (ncol - len(r)) for r in body]
    cols = _norm_columns(columns, ncol)

    per, pages, idx, first, last = _page_bounds(len(body), page_size, page_index)
    page_rows = body[first:last]
    limit = None if max_rows is None else max(1, int(max_rows))
    folded = 0
    if limit is not None and len(page_rows) > limit:
        folded = len(page_rows) - limit
        page_rows = page_rows[:limit]

    # 折叠掉的行既不会渲染，也不该参与列宽 / 对齐测量（2000×30 里 1800 行
    # 没人看，却要按列扫 6 万格）。一旦启用分页，列宽必须跨页稳定，仍扫全表。
    layout_rows = body if page_size is not None else page_rows
    aligns = _resolve_aligns(cols, layout_rows)
    widths, table_width = _measure_widths(head, has_head, layout_rows, cols,
                                          ncol, border, target, expand)

    out, trunc_cells, trunc_chars = _compose_blocks(
        head, has_head, page_rows, widths, aligns, chars)

    offset = 0
    if table_width > target:
        offset = max(0, min(int(scroll_offset), table_width - target))
        out = [slice_width(line, offset, offset + target) for line in out]
    else:
        out = [pad_to(line, target) for line in out]

    scroll = ScrollInfo(
        total_width=table_width,
        visible_width=min(table_width, target) if table_width else 0,
        offset=offset,
        max_offset=max(0, table_width - target),
    )
    page = PageInfo(
        total_rows=len(body), rows_per_page=per, page_count=pages,
        page_index=idx, first_row=first, last_row=last,
    )
    if folded:
        out.extend(_fold_lines(folded, limit, len(body), target))
    if footer:
        out.extend(_footer_lines(scroll, page, target))
    return TableRender(
        lines=tuple(out), widths=tuple(widths), table_width=table_width,
        target_width=target, scroll=scroll, page=page, border=border,
        folded_rows=folded, truncated_cells=trunc_cells,
        truncated_chars=trunc_chars)


def _fold_lines(folded: int, limit: int, total: int, target: int) -> List[str]:
    """折叠提示（i18n ``table.v2.folded_hint``），按目标宽折行并补齐。"""
    text = message("table.v2.folded_hint", folded=folded, limit=limit,
                   total=total)
    return [pad_to(line, target) for line in wrap_cell(text, target)]


def _footer_lines(scroll: ScrollInfo, page: PageInfo, target: int) -> List[str]:
    """滚动 / 分页提示（i18n keyed），逐行按目标宽折行并补齐。"""
    hints: List[str] = []
    if scroll.scrollable:
        hints.append(message(
            "table.v2.scroll_hint", total=scroll.total_width,
            visible=scroll.visible_width, offset=scroll.offset,
            max_offset=scroll.max_offset))
    if page.paged:
        hints.append(message(
            "table.v2.page_hint", page=page.page_index + 1,
            pages=page.page_count, rows=page.total_rows,
            per_page=page.rows_per_page))
    out: List[str] = []
    for hint in hints:
        out.extend(pad_to(line, target) for line in wrap_cell(hint, target))
    return out


def render_table_text(headers: Sequence[str] = (),
                      rows: Sequence[Sequence[str]] = (),
                      **kw) -> str:
    """:func:`render_table` 的字符串便捷入口。"""
    return render_table(headers, rows, **kw).text()


__all__ = [
    "LANGUAGES", "I18N_KEYS", "Column", "ScrollInfo", "PageInfo",
    "TableRender", "message", "clusters", "cluster_width", "display_width",
    "pad_to", "slice_width", "wrap_cell", "render_table", "render_table_text",
]
