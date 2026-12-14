# -*- coding: utf-8 -*-
"""纯文本表格渲染 · 可逐字节断言。

为什么单独有这一个模块
----------------------
门禁台账里 `render_table` 那条被反复引用：表格「没渲染出来」时，没人能拿
一整串文本证明「它应该长什么样」。本模块只做一件事——把表格数据映射成
**确定的字符串**：不 `print`、不读终端宽度、不写文件。因此测试里可以直接
`str == str` 逐字节钉住，而不是断言「包含某某片段」。

[2026-11-10 定位] 本模块**不在生产渲染路径上**：全仓调用方只有
``tests/text_table_test.py``。用户屏幕上的表格走
``cli/render/tables.py::render_table``（TUI 另有 ``cli/tui_table_v2.py``）。
这里修好切点不会改变用户看到的框线——不要把它当成「屏幕问题已修」的证据。

宽度只有一套
------------
显示宽度一律委托 :func:`xlly_harness.cli.widths.dw`（本模块 ``from .widths
import dw``；需求文中写的 ``from ..widths`` 会指到 ``xlly_harness.widths``，
不存在，按实际包层级用 ``.widths``）。本模块**不实现**也不缓存第二套
东亚宽度：同屏文字只要出现两套宽度答案，边框就会歪 1–N 列。

默认策略为什么是 ERROR
----------------------
``OVERFLOW_ERROR`` 是默认值。理由：悄悄截断等于数据丢失，而用户从渲染
结果上**看不出**少了几个字——表格看起来「正常」，实际已经骗了人。要截断
必须显式选 ``OVERFLOW_TRUNCATE``，要折行必须显式选 ``OVERFLOW_WRAP``。

约定
----
* 列宽守恒：``sum(widths) + leftover == total`` 且 ``sum(widths) <= total``。
  分配只用整数除法与整数余数排序，**不用 round()**：``round(0.5) == 0``、
  ``round(99.5) == 100`` 会把「手算」变成「猜」。余数按「小数部分大者优先、
  同分按声明顺序」逐个 +1。
* ``render_table`` 的 ``total`` 是**整表宽度**（含左右边框与每个单元格两侧
  各 1 空格），内容可用宽度为 ``budget = total - (3*列数 + 1)``；因此整表
  宽度 ``+ leftover == total``。列达 ``max`` 触顶时整表会**短于** ``total``，
  不会补空格假装占满。低层 ``allocate_widths`` 的 ``total`` 则是内容宽度
  预算，两者差一个 :func:`table_overhead`。
* ``CENTER`` 的奇数余量：多出的 1 列固定放在**右侧**（``left = gap // 2``），
  由测试 ``center_odd_gap_goes_right`` 钉住，不存在「有时左有时右」。
* 单元格内的 ``\\n`` 先拆成逻辑行，再各自按策略处理；同一表格行里多行
  单元格按最高者补齐空行。
* 折行与截断都以 ``dw`` 为判据做「最长可放前缀」搜索，因此不会把组合
  字符、ZWJ 连写或非 BMP 字符从中间切开（Python 3 字符串以码点计，
  非 BMP 字符是一个码点；这里额外保证不把它与附加符拆散）。
* 面向用户的文案全部走 i18n key；文件末尾 ``I18N_ENTRIES`` 是待合并词条块，
  10 个预设语种齐全，占位符跨语种一致。表头与单元格内容由调用方传入，
  本模块不硬编码任何业务文字。

零第三方依赖，纯标准库。本轮只在 Windows 实跑。
"""
from __future__ import annotations

from ..i18n import current as _i18n_current
from ..i18n import t as _i18n_t
from ..quiet import note as _qnote
from .widths import cluster_end
from .widths import dw
from .widths import pad as _widths_pad
from .widths import trunc as _widths_trunc

__all__ = [
    # 溢出策略
    "OVERFLOW_ERROR", "OVERFLOW_WRAP", "OVERFLOW_TRUNCATE", "OVERFLOW_STRATEGIES",
    # 对齐
    "ALIGN_LEFT", "ALIGN_RIGHT", "ALIGN_CENTER", "ALIGNS",
    # 边框
    "BORDER_ASCII", "BORDER_BOX", "BORDERS",
    # 错误码
    "CODE_EMPTY_HEADERS", "CODE_BAD_TOTAL", "CODE_TOO_NARROW", "CODE_OVERFLOW",
    "CODE_ROW_TOO_FEW", "CODE_ROW_TOO_MANY", "CODE_BAD_WIDTH",
    "CODE_BAD_WIDTH_COUNT", "CODE_BAD_STRATEGY", "CODE_BAD_ALIGN",
    "CODE_BAD_ALIGN_COUNT", "CODE_BAD_BORDER",
    # 对外函数 / 类型
    "TableError", "table_overhead", "allocate_widths", "wrap_text",
    "truncate_text", "pad_cell", "render_table", "I18N_ENTRIES",
]

# ═══════════════════════════════════════════════════════
# 枚举值：字符串常量，便于跨进程 / JSON 传输与日志断言
# ═══════════════════════════════════════════════════════
OVERFLOW_ERROR = "error"          # 放不下就报错（默认，绝不静默截断）
OVERFLOW_WRAP = "wrap"            # 按 dw 折行
OVERFLOW_TRUNCATE = "truncate"    # 截断并以省略号收尾（省略号占 1 列）
OVERFLOW_STRATEGIES = (OVERFLOW_ERROR, OVERFLOW_WRAP, OVERFLOW_TRUNCATE)

ALIGN_LEFT = "left"
ALIGN_RIGHT = "right"
ALIGN_CENTER = "center"
ALIGNS = (ALIGN_LEFT, ALIGN_RIGHT, ALIGN_CENTER)

BORDER_ASCII = "ascii"
BORDER_BOX = "box"
BORDERS = (BORDER_ASCII, BORDER_BOX)

#: 默认省略标记。``dw("…") == 1``（ambiguous -> 1），需求要求省略号占 1 列。
ELLIPSIS = "…"

# ═══════════════════════════════════════════════════════
# 错误码：稳定、可断言，不给用户看（用户看的是 i18n 文案）
# ═══════════════════════════════════════════════════════
CODE_EMPTY_HEADERS = "TABLE_E_EMPTY_HEADERS"
CODE_BAD_TOTAL = "TABLE_E_BAD_TOTAL"
CODE_TOO_NARROW = "TABLE_E_TOO_NARROW"
CODE_OVERFLOW = "TABLE_E_OVERFLOW"
CODE_ROW_TOO_FEW = "TABLE_E_ROW_TOO_FEW"
CODE_ROW_TOO_MANY = "TABLE_E_ROW_TOO_MANY"
CODE_BAD_WIDTH = "TABLE_E_BAD_WIDTH"
CODE_BAD_WIDTH_COUNT = "TABLE_E_BAD_WIDTH_COUNT"
CODE_BAD_STRATEGY = "TABLE_E_BAD_STRATEGY"
CODE_BAD_ALIGN = "TABLE_E_BAD_ALIGN"
CODE_BAD_ALIGN_COUNT = "TABLE_E_BAD_ALIGN_COUNT"
CODE_BAD_BORDER = "TABLE_E_BAD_BORDER"

_ERROR_KEYS = {
    CODE_EMPTY_HEADERS: "cli.text_table.error.empty_headers",
    CODE_BAD_TOTAL: "cli.text_table.error.bad_total",
    CODE_TOO_NARROW: "cli.text_table.error.too_narrow",
    CODE_OVERFLOW: "cli.text_table.error.overflow",
    CODE_ROW_TOO_FEW: "cli.text_table.error.row_too_few",
    CODE_ROW_TOO_MANY: "cli.text_table.error.row_too_many",
    CODE_BAD_WIDTH: "cli.text_table.error.bad_width",
    CODE_BAD_WIDTH_COUNT: "cli.text_table.error.bad_width_count",
    CODE_BAD_STRATEGY: "cli.text_table.error.bad_strategy",
    CODE_BAD_ALIGN: "cli.text_table.error.bad_align",
    CODE_BAD_ALIGN_COUNT: "cli.text_table.error.bad_align_count",
    CODE_BAD_BORDER: "cli.text_table.error.bad_border",
}

#: 错误对象上会挂的字段名（测试与调用方都可直接读属性）。
_ERROR_FIELDS = (
    "column", "needed", "available", "row", "expected", "actual",
    "strategy", "align", "border", "total", "min_width", "max_width",
    "columns", "mins", "maxs", "allowed",
)

_BORDERS = {
    BORDER_ASCII: {
        "h": "-", "v": "|",
        "tl": "+", "tm": "+", "tr": "+",
        "ml": "+", "mm": "+", "mr": "+",
        "bl": "+", "bm": "+", "br": "+",
    },
    BORDER_BOX: {
        "h": "─", "v": "│",
        "tl": "┌", "tm": "┬", "tr": "┐",
        "ml": "├", "mm": "┼", "mr": "┤",
        "bl": "└", "bm": "┴", "br": "┘",
    },
}


def _lang():
    """当前界面语言；取不到就回落 ``en``（不让报错路径再炸一次）。"""
    try:
        return _i18n_current()
    except Exception as exc:                       # noqa: BLE001
        _qnote(exc, "cli/text_table.py:_lang")
        return "en"


def _msg(message_key, **params):
    """按 i18n key 取文案。

    第一个形参**故意不叫** ``key``：``i18n.t(key, **kw)`` 的形参就叫 ``key``，
    若这里也叫 ``key``，调用方写 ``_msg(key=...)`` 会撞成
    ``TypeError: got multiple values for argument 'key'``（本项目已踩过两次）。

    词条尚未并入 ``i18n._MESSAGES`` 时 ``t()`` 按既有契约返回 key 本身；
    此时用本模块 ``I18N_ENTRIES`` 兜底，保证报错信息仍可读。
    """
    text = ""
    try:
        text = _i18n_t(message_key, **params)
    except Exception as exc:                       # noqa: BLE001
        _qnote(exc, "cli/text_table.py:_msg")
        text = message_key
    if text == message_key:
        entry = I18N_ENTRIES.get(message_key) or {}
        text = entry.get(_lang()) or entry.get("en") or message_key
        if params:
            try:
                text = text.format(**params)
            except (KeyError, IndexError, ValueError) as exc:  # noqa: BLE001
                _qnote(exc, "cli/text_table.py:_msg.format")
    return text


class TableError(Exception):
    """表格渲染的结构化错误。

    ``.code`` 是稳定错误码（见 ``CODE_*``），其余字段按错误类型挂在属性上，
    例如溢出错误带 ``column`` / ``needed`` / ``available``；``str(err)`` 才是
    面向用户的本地化文案。
    """

    def __init__(self, code, **fields):
        self.code = code
        self.fields = dict(fields)
        for name in _ERROR_FIELDS:
            setattr(self, name, fields.get(name))
        super().__init__(self._text())

    def _text(self):
        message_key = _ERROR_KEYS.get(self.code)
        if message_key is None:
            return self.code
        return _msg(message_key, **{k: v for k, v in self.fields.items()
                                    if v is not None})


# ═══════════════════════════════════════════════════════
# 列宽分配：整数运算 + 最大余数法（禁用 round）
# ═══════════════════════════════════════════════════════
def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def table_overhead(ncols):
    """整表里「非内容」的列数：每列左右各 1 空格 + ``ncols+1`` 根竖线。"""
    return 3 * ncols + 1


def _check_width_columns(ncols, mins, maxs):
    if len(maxs) != ncols:
        raise TableError(CODE_BAD_WIDTH_COUNT, columns=ncols,
                         mins=ncols, maxs=len(maxs))
    for i in range(ncols):
        lo, hi = mins[i], maxs[i]
        if not _is_int(lo) or not _is_int(hi) or lo < 1 or hi < lo:
            raise TableError(CODE_BAD_WIDTH, column=i,
                             min_width=lo, max_width=hi)


def allocate_widths(total, mins, maxs):
    """把内容宽度预算 ``total`` 分给各列，返回 ``(widths, leftover)``。

    这里的 ``total`` 是**列宽之和**的预算；``render_table`` 传进来的是
    ``整表宽度 - table_overhead(列数)``。

    规则（可手工复算）：

    1. 每列先拿 ``mins[i]``；若 ``sum(mins) > total`` 抛 ``CODE_TOO_NARROW``。
    2. 剩余 ``spare = total - sum(mins)``；每列还能长 ``cap = maxs[i]-mins[i]``。
    3. ``spare >= sum(cap)`` 时全部拿满 ``maxs``，多出的进 ``leftover``。
    4. 否则按 ``cap`` 比例分：``floor = spare*cap // sum(cap)``，
       余数 ``rem = spare*cap % sum(cap)``（整数余数，等价于小数部分，
       且不受浮点误差影响）；``leftover = spare - sum(floor)`` 个名额
       按「``rem`` 大者优先、同分按声明顺序」每列 +1。

    返回的 ``widths`` 恒满足 ``sum(widths) + leftover == total`` 且
    ``sum(widths) <= total``。
    """
    n = len(mins)
    if n == 0:
        raise TableError(CODE_EMPTY_HEADERS)
    if not _is_int(total) or total <= 0:
        raise TableError(CODE_BAD_TOTAL, total=total)
    _check_width_columns(n, mins, maxs)
    used = sum(mins)
    if used > total:
        raise TableError(CODE_TOO_NARROW, available=total, needed=used)
    spare = total - used
    caps = [maxs[i] - mins[i] for i in range(n)]
    cap_sum = sum(caps)
    if spare == 0 or cap_sum == 0:
        return list(mins), total - used
    if cap_sum <= spare:
        return list(maxs), total - sum(maxs)
    floors = [(spare * c) // cap_sum for c in caps]
    rems = [(spare * c) % cap_sum for c in caps]
    left = spare - sum(floors)
    order = sorted(range(n), key=lambda i: (-rems[i], i))
    for k in range(left):
        floors[order[k]] += 1
    widths = [mins[i] + floors[i] for i in range(n)]
    return widths, total - sum(widths)


# ═══════════════════════════════════════════════════════
# 折行 / 截断 / 补齐：一律以 dw 为唯一判据
# ═══════════════════════════════════════════════════════
def _fit_prefix(s, start, width):
    """从 ``start`` 起最长可放前缀的结束下标（放不下任何码点时返回 ``start``）。

    切点只落在**字素簇边界**上（边界判定与量宽都委托 ``cli.widths``）：按
    码点累加会在 ``❤️``（基字符 + VS16）、``🇨🇳``（一对区域指示符）这类
    「前缀比整簇窄」的序列中途停下，把一簇劈成两截。

    [2026-11-10 更正范围] 这是**非生产路径的同类修复**：本模块的调用方只有
    ``tests/text_table_test.py``，用户屏幕上的表格走
    ``cli/render/tables.py::render_table`` → ``ui_text.split_visible`` /
    ``wrap_spans``。所以它不会改变用户看到的框线——用户可见的「右框线错开」
    根因是 ``dw`` 按码点累加（已在 ``df265d45`` 修），切点问题在
    ``ui_text``（本轮的修复）。两处同属一类错误，但不是同一条链路。

    宽度判据仍然只问 ``dw``，这里只负责选切点。
    """
    n = len(s)
    end = start
    best = start
    while end < n:
        nxt = cluster_end(s, end)
        if dw(s[start:nxt]) > width:
            break
        end = nxt
        best = end
    return best


def wrap_text(text, width, column="-"):
    """按显示宽度折行，返回行列表（空串返回 ``[""]``）。

    单个字素簇就比 ``width`` 宽时无法折行——抛 ``CODE_OVERFLOW``，不静默
    产出参差的表格。切点只落在字素簇边界上，旗标 / 组合符 / ZWJ 序列不会
    被劈成两行。
    """
    if not _is_int(width) or width < 1:
        raise TableError(CODE_BAD_WIDTH, column=column,
                         min_width=width, max_width=width)
    s = str(text)
    if s == "":
        return [""]
    if dw(s) <= width:
        return [s]
    out = []
    start, n = 0, len(s)
    while start < n:
        end = _fit_prefix(s, start, width)
        if end <= start:
            end = cluster_end(s, start)
            raise TableError(CODE_OVERFLOW, column=column, needed=dw(s[start:end]),
                             available=width, strategy=OVERFLOW_WRAP)
        out.append(s[start:end])
        start = end
    return out


def truncate_text(text, width, ellipsis=ELLIPSIS):
    """按显示宽度截断，超出时以 ``ellipsis`` 收尾（省略号占 1 列）。

    切分与量宽都委托 ``cli.widths``（``trunc`` / ``dw``），与本项目其它
    渲染路径同一口径：截断点落在字素簇边界上，不会拆开组合字符、旗标或
    ZWJ 序列。
    """
    if not _is_int(width) or width <= 0:
        return ""
    return _widths_trunc(str(text), width, ellipsis)


def pad_cell(text, width, align=ALIGN_LEFT):
    """把单元格补到 ``width`` 列。

    ``CENTER`` 的奇数余量：``left = gap // 2``，多出的 1 列在**右侧**。
    补齐委托 ``cli.widths.pad``；``0`` / ``False`` / ``None`` 按字面量宽
    参与计算，不会被当成「空」。
    """
    return _widths_pad(text, width, align)


# ═══════════════════════════════════════════════════════
# 渲染
# ═══════════════════════════════════════════════════════
def _check_choice(value, allowed, code, field):
    if value not in allowed:
        raise TableError(code, **{field: value, "allowed": ", ".join(allowed)})


def _normalize_aligns(aligns, ncols):
    if aligns is None:
        return [ALIGN_LEFT] * ncols
    got = list(aligns)
    if len(got) != ncols:
        raise TableError(CODE_BAD_ALIGN_COUNT, columns=ncols, actual=len(got))
    for i, value in enumerate(got):
        if value not in ALIGNS:
            raise TableError(CODE_BAD_ALIGN, column=i, align=value,
                             allowed=", ".join(ALIGNS))
    return got


def _cell_lines(text, width, overflow, ellipsis, column):
    """把一个单元格变成若干物理行（``\\n`` 先拆，再按策略处理）。"""
    logical = str(text).split("\n")
    if overflow == OVERFLOW_ERROR:
        need = max(dw(line) for line in logical)
        if need > width:
            raise TableError(CODE_OVERFLOW, column=column, needed=need,
                             available=width, strategy=OVERFLOW_ERROR)
        return logical
    if overflow == OVERFLOW_WRAP:
        out = []
        for line in logical:
            out.extend(wrap_text(line, width, column))
        return out or [""]
    return [truncate_text(line, width, ellipsis) for line in logical]


def _rule(widths, left, mid, right, horizontal):
    return left + mid.join(horizontal * (w + 2) for w in widths) + right


def _render_block(blocks, widths, aligns, spec):
    """把「每个单元格一组行」渲染成表格行（高度取最大，短者补空）。"""
    height = max(len(b) for b in blocks)
    lines = []
    for r in range(0, height):
        parts = []
        for i, block in enumerate(blocks):
            text = block[r] if r < len(block) else ""
            parts.append(" " + pad_cell(text, widths[i], aligns[i]) + " ")
        lines.append(spec["v"] + spec["v"].join(parts) + spec["v"])
    return lines


def _row_blocks(cells, widths, overflow, ellipsis, headers):
    return [_cell_lines(cell, widths[i], overflow, ellipsis, headers[i])
            for i, cell in enumerate(cells)]


def render_table(headers, rows, *, total, mins=None, maxs=None, aligns=None,
                 overflow=OVERFLOW_ERROR, border=BORDER_ASCII,
                 ellipsis=ELLIPSIS):
    """渲染表格，返回不含末尾换行的多行字符串。

    参数
    ----
    headers:
        表头文本列表。**不能为空**——没有列的表格语义不明（``CODE_EMPTY_HEADERS``）。
    rows:
        行列表，每行单元格数必须与表头列数相等；少于/多于分别报
        ``CODE_ROW_TOO_FEW`` / ``CODE_ROW_TOO_MANY``，不补齐也不丢弃。
        ``rows=[]`` 时只渲染表头（上边框 + 表头 + 下边框）。
    total:
        **整表**总列数（含左右边框与每个单元格两侧各 1 空格）。内容可用宽度
        为 ``total - table_overhead(列数)``。
    mins / maxs:
        每列的最小/最大**内容**宽度（不含边框与两侧空格）。缺省为全 1 /
        全 ``total``。
    aligns:
        每列对齐方式，缺省全 ``LEFT``。
    overflow:
        溢出策略，默认 ``OVERFLOW_ERROR``（理由见模块 docstring）。
    border:
        ``BORDER_ASCII`` 或 ``BORDER_BOX``。
    ellipsis:
        截断时的省略标记，默认 ``"…"``（占 1 列）。
    """
    names = [str(h) for h in headers]
    ncols = len(names)
    if ncols == 0:
        raise TableError(CODE_EMPTY_HEADERS)
    _check_choice(overflow, OVERFLOW_STRATEGIES, CODE_BAD_STRATEGY, "strategy")
    _check_choice(border, BORDERS, CODE_BAD_BORDER, "border")
    if not _is_int(total) or total <= 0:
        raise TableError(CODE_BAD_TOTAL, total=total)
    lo = [1] * ncols if mins is None else list(mins)
    hi = [total] * ncols if maxs is None else list(maxs)
    _check_width_columns(ncols, lo, hi)
    budget = total - table_overhead(ncols)
    if budget < 1 or sum(lo) > budget:
        raise TableError(CODE_TOO_NARROW, available=budget, needed=sum(lo))
    widths, _leftover = allocate_widths(budget, lo, hi)
    col_aligns = _normalize_aligns(aligns, ncols)
    body = [list(row) for row in rows]
    for r, row in enumerate(body):
        if len(row) < ncols:
            raise TableError(CODE_ROW_TOO_FEW, row=r, actual=len(row),
                             expected=ncols)
        if len(row) > ncols:
            raise TableError(CODE_ROW_TOO_MANY, row=r, actual=len(row),
                             expected=ncols)
    spec = _BORDERS[border]
    lines = [_rule(widths, spec["tl"], spec["tm"], spec["tr"], spec["h"])]
    lines.extend(_render_block(
        _row_blocks(names, widths, overflow, ellipsis, names),
        widths, col_aligns, spec))
    if body:
        lines.append(_rule(widths, spec["ml"], spec["mm"], spec["mr"], spec["h"]))
        for row in body:
            lines.extend(_render_block(
                _row_blocks(row, widths, overflow, ellipsis, names),
                widths, col_aligns, spec))
    lines.append(_rule(widths, spec["bl"], spec["bm"], spec["br"], spec["h"]))
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════
# i18n 词条（10 语种；由文档 owner 合并进 i18n_data 后即可被 t() 直接取到）
# ═══════════════════════════════════════════════════════
I18N_ENTRIES = {
    "cli.text_table.error.empty_headers": {
        "zh": "表格至少需要一列表头（headers 为空）",
        "en": "A table needs at least one header column (headers is empty)",
        "ja": "表には少なくとも 1 列のヘッダーが必要です（headers が空です）",
        "ko": "표에는 최소 한 개의 헤더 열이 필요합니다(headers가 비어 있음)",
        "es": "Una tabla necesita al menos una columna de encabezado (headers está vacío)",
        "fr": "Un tableau doit avoir au moins une colonne d'en-tête (headers est vide)",
        "de": "Eine Tabelle braucht mindestens eine Kopfspalte (headers ist leer)",
        "ru": "Таблице нужен хотя бы один столбец заголовка (headers пуст)",
        "pt": "Uma tabela precisa de pelo menos uma coluna de cabeçalho (headers está vazio)",
        "zh-TW": "表格至少需要一列表頭（headers 為空）",
    },
    "cli.text_table.error.bad_total": {
        "zh": "表格总宽度 {total} 非法：必须是大于 0 的整数",
        "en": "Invalid total width {total}: must be an integer greater than 0",
        "ja": "表の総幅 {total} は不正です。0 より大きい整数にしてください",
        "ko": "표 전체 너비 {total}이(가) 잘못되었습니다. 0보다 큰 정수여야 합니다",
        "es": "Ancho total no válido {total}: debe ser un entero mayor que 0",
        "fr": "Largeur totale invalide {total} : doit être un entier supérieur à 0",
        "de": "Ungültige Gesamtbreite {total}: muss eine ganze Zahl größer als 0 sein",
        "ru": "Недопустимая общая ширина {total}: должно быть целое число больше 0",
        "pt": "Largura total inválida {total}: deve ser um inteiro maior que 0",
        "zh-TW": "表格總寬度 {total} 非法：必須是大於 0 的整數",
    },
    "cli.text_table.error.too_narrow": {
        "zh": "可用总宽度只有 {available} 列，小于各列最小宽度之和 {needed} 列",
        "en": "Total width {available} is smaller than the sum of column minimums {needed}",
        "ja": "使用できる総幅は {available} 列で、各列の最小幅の合計 {needed} 列より小さいです",
        "ko": "사용 가능한 전체 너비가 {available}열로, 각 열 최소 너비 합 {needed}열보다 작습니다",
        "es": "El ancho total {available} es menor que la suma de los mínimos de columna {needed}",
        "fr": "La largeur totale {available} est inférieure à la somme des minimums de colonnes {needed}",
        "de": "Die Gesamtbreite {available} ist kleiner als die Summe der Spaltenminima {needed}",
        "ru": "Общая ширина {available} меньше суммы минимальных ширин столбцов {needed}",
        "pt": "A largura total {available} é menor que a soma dos mínimos das colunas {needed}",
        "zh-TW": "可用總寬度只有 {available} 欄，小於各欄最小寬度之和 {needed} 欄",
    },
    "cli.text_table.error.overflow": {
        "zh": "列「{column}」的内容需要 {needed} 列，实际只有 {available} 列（策略：{strategy}）",
        "en": "Column \"{column}\" needs {needed} columns but only {available} are available (strategy: {strategy})",
        "ja": "列「{column}」の内容には {needed} 列必要ですが、実際は {available} 列しかありません（方式：{strategy}）",
        "ko": "열 \"{column}\"의 내용에 {needed}열이 필요하지만 실제로는 {available}열만 있습니다(방식: {strategy})",
        "es": "La columna «{column}» necesita {needed} columnas pero solo hay {available} (estrategia: {strategy})",
        "fr": "La colonne « {column} » nécessite {needed} colonnes mais seulement {available} sont disponibles (stratégie : {strategy})",
        "de": "Spalte „{column}“ braucht {needed} Spalten, es sind aber nur {available} verfügbar (Strategie: {strategy})",
        "ru": "Столбцу «{column}» нужно {needed} столбцов, а доступно только {available} (стратегия: {strategy})",
        "pt": "A coluna «{column}» precisa de {needed} colunas, mas há apenas {available} (estratégia: {strategy})",
        "zh-TW": "欄「{column}」的內容需要 {needed} 欄，實際只有 {available} 欄（策略：{strategy}）",
    },
    "cli.text_table.error.row_too_few": {
        "zh": "第 {row} 行只有 {actual} 个单元格，表头有 {expected} 列",
        "en": "Row {row} has {actual} cells but the header has {expected} columns",
        "ja": "{row} 行目のセルは {actual} 個で、ヘッダーの {expected} 列より少ないです",
        "ko": "{row}번째 행의 셀이 {actual}개로, 헤더의 {expected}열보다 적습니다",
        "es": "La fila {row} tiene {actual} celdas y el encabezado tiene {expected} columnas",
        "fr": "La ligne {row} contient {actual} cellules et l'en-tête {expected} colonnes",
        "de": "Zeile {row} hat {actual} Zellen, die Kopfzeile hat {expected} Spalten",
        "ru": "В строке {row} {actual} ячеек, а в заголовке {expected} столбцов",
        "pt": "A linha {row} tem {actual} células e o cabeçalho tem {expected} colunas",
        "zh-TW": "第 {row} 列只有 {actual} 個儲存格，表頭有 {expected} 欄",
    },
    "cli.text_table.error.row_too_many": {
        "zh": "第 {row} 行有 {actual} 个单元格，多于表头的 {expected} 列",
        "en": "Row {row} has {actual} cells, more than the header's {expected} columns",
        "ja": "{row} 行目のセルは {actual} 個で、ヘッダーの {expected} 列より多いです",
        "ko": "{row}번째 행의 셀이 {actual}개로, 헤더의 {expected}열보다 많습니다",
        "es": "La fila {row} tiene {actual} celdas, más que las {expected} columnas del encabezado",
        "fr": "La ligne {row} contient {actual} cellules, plus que les {expected} colonnes de l'en-tête",
        "de": "Zeile {row} hat {actual} Zellen, mehr als die {expected} Spalten der Kopfzeile",
        "ru": "В строке {row} {actual} ячеек — больше, чем {expected} столбцов заголовка",
        "pt": "A linha {row} tem {actual} células, mais que as {expected} colunas do cabeçalho",
        "zh-TW": "第 {row} 列有 {actual} 個儲存格，多於表頭的 {expected} 欄",
    },
    "cli.text_table.error.bad_width": {
        "zh": "列「{column}」的宽度配置非法：最小 {min_width}、最大 {max_width}（需满足 1 ≤ 最小 ≤ 最大）",
        "en": "Invalid width config for column \"{column}\": min {min_width}, max {max_width} (requires 1 <= min <= max)",
        "ja": "列「{column}」の幅設定が不正です：最小 {min_width}、最大 {max_width}（1 ≤ 最小 ≤ 最大 が必要）",
        "ko": "열 \"{column}\"의 너비 설정이 잘못되었습니다: 최소 {min_width}, 최대 {max_width}(1 ≤ 최소 ≤ 최대 필요)",
        "es": "Configuración de ancho no válida para la columna «{column}»: mín {min_width}, máx {max_width} (se requiere 1 <= mín <= máx)",
        "fr": "Configuration de largeur invalide pour la colonne « {column} » : min {min_width}, max {max_width} (il faut 1 <= min <= max)",
        "de": "Ungültige Breitenkonfiguration für Spalte „{column}“: min {min_width}, max {max_width} (erfordert 1 <= min <= max)",
        "ru": "Недопустимая настройка ширины столбца «{column}»: мин {min_width}, макс {max_width} (требуется 1 <= мин <= макс)",
        "pt": "Configuração de largura inválida para a coluna «{column}»: mín {min_width}, máx {max_width} (requer 1 <= mín <= máx)",
        "zh-TW": "欄「{column}」的寬度設定非法：最小 {min_width}、最大 {max_width}（需滿足 1 ≤ 最小 ≤ 最大）",
    },
    "cli.text_table.error.bad_width_count": {
        "zh": "宽度配置条数与表头列数不一致：表头 {columns} 列，min {mins} 条、max {maxs} 条",
        "en": "Width config count does not match header columns: {columns} columns, {mins} min, {maxs} max",
        "ja": "幅設定の数がヘッダー列数と一致しません：ヘッダー {columns} 列、min {mins} 件、max {maxs} 件",
        "ko": "너비 설정 개수가 헤더 열 수와 다릅니다: 헤더 {columns}열, min {mins}개, max {maxs}개",
        "es": "El número de configuraciones de ancho no coincide con las columnas: {columns} columnas, {mins} mín, {maxs} máx",
        "fr": "Le nombre de configurations de largeur ne correspond pas aux colonnes : {columns} colonnes, {mins} min, {maxs} max",
        "de": "Die Anzahl der Breitenkonfigurationen passt nicht zu den Kopfspalten: {columns} Spalten, {mins} min, {maxs} max",
        "ru": "Число настроек ширины не совпадает с числом столбцов заголовка: {columns} столбцов, {mins} мин, {maxs} макс",
        "pt": "O número de configurações de largura não corresponde às colunas: {columns} colunas, {mins} mín, {maxs} máx",
        "zh-TW": "寬度設定筆數與表頭欄數不一致：表頭 {columns} 欄，min {mins} 筆、max {maxs} 筆",
    },
    "cli.text_table.error.bad_strategy": {
        "zh": "未知溢出策略 {strategy}；可用：{allowed}",
        "en": "Unknown overflow strategy {strategy}; available: {allowed}",
        "ja": "不明なオーバーフロー方式 {strategy} です。使用可能：{allowed}",
        "ko": "알 수 없는 오버플로 방식 {strategy}입니다. 사용 가능: {allowed}",
        "es": "Estrategia de desbordamiento desconocida {strategy}; disponibles: {allowed}",
        "fr": "Stratégie de débordement inconnue {strategy} ; disponibles : {allowed}",
        "de": "Unbekannte Überlaufstrategie {strategy}; verfügbar: {allowed}",
        "ru": "Неизвестная стратегия переполнения {strategy}; доступны: {allowed}",
        "pt": "Estratégia de transbordo desconhecida {strategy}; disponíveis: {allowed}",
        "zh-TW": "未知的溢位策略 {strategy}；可用：{allowed}",
    },
    "cli.text_table.error.bad_align": {
        "zh": "列「{column}」的对齐方式 {align} 未知；可用：{allowed}",
        "en": "Unknown alignment {align} for column \"{column}\"; available: {allowed}",
        "ja": "列「{column}」の整列方式 {align} は不明です。使用可能：{allowed}",
        "ko": "열 \"{column}\"의 정렬 방식 {align}을(를) 알 수 없습니다. 사용 가능: {allowed}",
        "es": "Alineación desconocida {align} para la columna «{column}»; disponibles: {allowed}",
        "fr": "Alignement inconnu {align} pour la colonne « {column} » ; disponibles : {allowed}",
        "de": "Unbekannte Ausrichtung {align} für Spalte „{column}“; verfügbar: {allowed}",
        "ru": "Неизвестное выравнивание {align} для столбца «{column}»; доступны: {allowed}",
        "pt": "Alinhamento desconhecido {align} para a coluna «{column}»; disponíveis: {allowed}",
        "zh-TW": "欄「{column}」的對齊方式 {align} 未知；可用：{allowed}",
    },
    "cli.text_table.error.bad_align_count": {
        "zh": "对齐配置条数与表头列数不一致：表头 {columns} 列，aligns {actual} 条",
        "en": "Alignment config count does not match header columns: {columns} columns, {actual} aligns",
        "ja": "整列設定の数がヘッダー列数と一致しません：ヘッダー {columns} 列、aligns {actual} 件",
        "ko": "정렬 설정 개수가 헤더 열 수와 다릅니다: 헤더 {columns}열, aligns {actual}개",
        "es": "El número de alineaciones no coincide con las columnas: {columns} columnas, {actual} alineaciones",
        "fr": "Le nombre d'alignements ne correspond pas aux colonnes : {columns} colonnes, {actual} alignements",
        "de": "Die Anzahl der Ausrichtungen passt nicht zu den Kopfspalten: {columns} Spalten, {actual} Ausrichtungen",
        "ru": "Число настроек выравнивания не совпадает с числом столбцов: {columns} столбцов, {actual} настроек",
        "pt": "O número de alinhamentos não corresponde às colunas: {columns} colunas, {actual} alinhamentos",
        "zh-TW": "對齊設定筆數與表頭欄數不一致：表頭 {columns} 欄，aligns {actual} 筆",
    },
    "cli.text_table.error.bad_border": {
        "zh": "未知边框样式 {border}；可用：{allowed}",
        "en": "Unknown border style {border}; available: {allowed}",
        "ja": "不明な罫線スタイル {border} です。使用可能：{allowed}",
        "ko": "알 수 없는 테두리 스타일 {border}입니다. 사용 가능: {allowed}",
        "es": "Estilo de borde desconocido {border}; disponibles: {allowed}",
        "fr": "Style de bordure inconnu {border} ; disponibles : {allowed}",
        "de": "Unbekannter Rahmenstil {border}; verfügbar: {allowed}",
        "ru": "Неизвестный стиль рамки {border}; доступны: {allowed}",
        "pt": "Estilo de borda desconhecido {border}; disponíveis: {allowed}",
        "zh-TW": "未知的邊框樣式 {border}；可用：{allowed}",
    },
}
