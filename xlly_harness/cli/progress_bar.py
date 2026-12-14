# -*- coding: utf-8 -*-
"""终端进度条与阶段条（纯标准库 · 单行原地覆写友好）。

为什么单独成模块
----------------
长任务在 TUI 里最怕两件事：看不出走到第几步、看不出是不是卡住了。旧实现散落在
``cli/spinner.py``（单行动画）与各工具自拼的百分数字符串里，问题不在「有没有
进度条」，而在**同一件事有两套算法**：一套按浮点比例四舍五入，一套按整数截断，
同一次执行在日志与界面里会出现 33% / 34% 两个读数。本模块把「格数、百分比、
阶段标记」收成一份整数算法，并明确不承担光标控制。

契约（每条都有对应的常驻断言）
------------------------------
1. 宽度只有 ``cli.widths.dw`` 一个事实源。本模块不自己判定宽字符，也不维护
   任何字形宽度表——百分比字段的对齐就靠 ``dw`` 量出来的差值补空格。
2. ``done`` / ``total`` 都是非负整数；格数与百分比一律用 ``divmod`` 取整，
   不做四舍五入。``done < total`` 时填充格数必然小于 ``width``（整数除法
   保证），``done == total`` 时恰好满格并追加完成标记。
   ``done > total`` **不抛异常**：渲染层没有权力中断正在跑的任务，一律夹到
   满格，并在尾部追加 ``+N``（N 为超出量）显式暴露，不静默吞掉。此时完成
   标记换成 ``!`` 而不是 ``✓``——``done > total`` 说明对任务规模的认知已经
   错了，不能和「正常完成」盖同一个章。
3. ``total == 0`` 显式表示「总量未知」，走不确定进度样式（滚动占位），
   不输出百分比，也不会出现满格；``total=None`` 抛 ``TypeError``，
   负值抛 ``ValueError``。``width <= 0`` 也抛 ``ValueError``——那是调用方的
   静态配置错误，不是运行期数据错误，两者不可混为一谈。
4. 收口：``render()`` 不返回换行，也不写 ``\\r`` / 光标控制。渲染权在
   ``cli/tui`` 一侧，本模块不碰任何流对象（模块里没有 print，也没有写 stdout）。
5. 非 TTY：``render_plain()`` 返回逐行文本，供日志与重定向使用；它和
   ``render()`` 的百分比由同一个 ``_pct_text`` 产生，不会出现两份读数。
   行数是契约：**固定两行**，第一行读数、第二行条形，末尾恰好一个换行；
   同一输入连续调用逐字符相同，日志里多条进度行才对得齐。
6. 阶段条：``render_stages()`` 用 ``·``（未完成）/ ``▶``（当前）/ ``✓``（完成）
   三种单字符图标；``current=None`` 表示尚未开始，与 ``0``（正在第一阶段）
   严格区分。
7. 文案：所有标签走 ``MESSAGES`` 的 10 语种词条，占位符跨语种一致；取值助手
   ``_tr(msg, ...)`` 的第一个形参叫 ``msg``，不叫 ``key``。语种四态必须分开：
   ``lang=None`` 才回落到全局当前语种；``lang=""`` / 纯空白抛 ``ValueError``
   （空串几乎总是「配置没读到」，不能与「明确不指定」合并）；非字符串
   （含 ``0`` / ``False``）抛 ``TypeError``；未知但非空的语种码回落默认语种。

已知边界（诚实登记，勿当成「已覆盖」）
--------------------------------------
  · 阶段条只输出单行；阶段名过长时**不截断**——截断阈值取决于调用方的可用
    列宽，本模块拿不到终端宽度，也不应该猜。调用方要用 ``dw`` 自己裁。
  · ``width`` 只约束**条形格数**，不约束整行。``render_plain`` 第一行是
    「百分比 + 步数/自定义 label」，``label`` 过长时第一行会**溢出** ``width``
    （例如 ``width=8`` 配 40 字中文 label，条形仍是 8 格，第一行远超 8 列）。
    这是已知行为：``label`` 的裁剪权在调用方，本模块不做截断，也不静默丢字。
  · 不确定进度的滚动只由 ``phase`` 驱动，不做计时。这样它是纯函数：同一输入
    同一输出，测试可逐字符断言；何时推进 ``phase`` 由渲染方决定。
  · 不判断是否 TTY：本模块无 I/O，``render_plain`` 与 ``render`` 都由调用方
    按场景选择，避免「库里偷偷看 sys.stdout」这种不可测行为。
  · **窄宽度下条形与百分数会有可见偏差，属已知观感问题，不是精度错误。**
    两者都是同一比值 ``done/total`` 的向下取整，只是单位不同：条形按
    ``width`` 格取整，百分数按 100 份取整。例如 ``width=4, done=1, total=3``
    条形是 1 格（25%），百分数写 33%——差 8 个百分点。当 ``total`` 能被
    ``width`` 整除时两者相等（如 ``width=3, done=1, total=3`` 都是 33），
    所以这不是普遍现象，只在不能整除时出现。加宽 ``width`` 可缩小偏差，
    但本模块不替调用方挑宽度。
  · 超出总量（``done > total``）时尾部标记形如 ``+2``，直接拼在行尾（状态
    字形之后），不做本地化：它是数量，不是文案。若未来引入 RTL 语种，后缀
    位置需按书写方向重算；当前 10 语种无 RTL，不影响。
"""
from __future__ import annotations

from .widths import dw
from ..i18n import DEFAULT_LANG, LANGS, current as _current_lang

__all__ = [
    "MESSAGES",
    "LANGS",
    "render",
    "render_plain",
    "render_stages",
]

#: 进度条字形：填充 / 空位 / 不确定进度的滚动头。
#: 三者都是单列宽（EAW 为 A 的框线字符），宽度必须交给 ``dw`` 量，
#: 这里只写字形，不写宽度数字。
_FILL = "█"
_EMPTY = "░"
_HEAD = "▒"

#: 阶段标记：未完成 / 当前 / 完成。单字符图标符合 TUI 的全字符图标要求。
_MARK_TODO = "·"
_MARK_CURRENT = "▶"
_MARK_DONE = "✓"

#: 超出总量时的状态字形。``done > total`` 说明调用方对任务规模的认知已经错了
#: （计数器多加，或任务真的膨胀），**不能**与「正常完成」共用 ``✓``：两者在
#: 字形层面必须可区分，否则界面会替一个可疑状态盖章「完成」。
_MARK_OVER = "!"

#: 阶段之间的分隔：两个半角空格。不用 ``·`` 当分隔，避免与未完成标记混淆
#: （那样 ``· a · b`` 里分不清哪个点是分隔、哪个点是状态）。
_STAGE_SEP = "  "

#: 百分比字段的固定列数：``100%`` 是 4 列。用 ``dw`` 补位而不是假定 ASCII，
#: 是为了让将来换成本地化数字时不会悄悄错位。
_PCT_CELLS = 4

#: 不确定进度里滚动头的最大长度；宽度不足时按 ``width // 3`` 收缩。
_HEAD_MAX = 3

#: 10 语种词条。key 集合与 ``i18n.LANGS`` 严格一致，占位符跨语种一致；
#: 新增 key 时十个语种一起加，测试会逐个比对占位符集合。
MESSAGES = {
    "progress.step": {
        "zh": "第 {done}/{total} 步",
        "en": "step {done}/{total}",
        "ja": "ステップ {done}/{total}",
        "ko": "{total}단계 중 {done}단계",
        "es": "paso {done}/{total}",
        "fr": "étape {done}/{total}",
        "de": "Schritt {done}/{total}",
        "ru": "шаг {done}/{total}",
        "pt": "etapa {done}/{total}",
        "zh-TW": "第 {done}/{total} 步",
    },
    "progress.unknown": {
        "zh": "总量未知",
        "en": "total unknown",
        "ja": "総数不明",
        "ko": "전체 개수 미확인",
        "es": "total desconocido",
        "fr": "total inconnu",
        "de": "Gesamtzahl unbekannt",
        "ru": "общее количество неизвестно",
        "pt": "total desconhecido",
        "zh-TW": "總量未知",
    },
    "progress.err.not_int": {
        "zh": "{field} 必须是整数（收到 {got}）",
        "en": "{field} must be an integer (got {got})",
        "ja": "{field} は整数でなければなりません（受信値 {got}）",
        "ko": "{field}은(는) 정수여야 합니다(받은 값 {got})",
        "es": "{field} debe ser un número entero (recibido {got})",
        "fr": "{field} doit être un entier (reçu {got})",
        "de": "{field} muss eine ganze Zahl sein (erhalten: {got})",
        "ru": "{field} должно быть целым числом (получено {got})",
        "pt": "{field} deve ser um número inteiro (recebido {got})",
        "zh-TW": "{field} 必須是整數（收到 {got}）",
    },
    "progress.err.negative": {
        "zh": "{field} 不能为负数（收到 {value}）",
        "en": "{field} must not be negative (got {value})",
        "ja": "{field} に負の値は指定できません（受信値 {value}）",
        "ko": "{field}은(는) 음수일 수 없습니다(받은 값 {value})",
        "es": "{field} no puede ser negativo (recibido {value})",
        "fr": "{field} ne peut pas être négatif (reçu {value})",
        "de": "{field} darf nicht negativ sein (erhalten: {value})",
        "ru": "{field} не может быть отрицательным (получено {value})",
        "pt": "{field} não pode ser negativo (recebido {value})",
        "zh-TW": "{field} 不能為負數（收到 {value}）",
    },
    "progress.err.current": {
        "zh": "current 必须是 0..{last} 的整数或 None（收到 {current}）",
        "en": "current must be an integer in 0..{last} or None (got {current})",
        "ja": "current は 0..{last} の整数または None でなければなりません（受信値 {current}）",
        "ko": "current은 0..{last} 범위의 정수 또는 None이어야 합니다(받은 값 {current})",
        "es": "current debe ser un entero entre 0 y {last}, o None (recibido {current})",
        "fr": "current doit être un entier entre 0 et {last}, ou None (reçu {current})",
        "de": "current muss eine ganze Zahl von 0 bis {last} oder None sein (erhalten: {current})",
        "ru": "current должно быть целым числом от 0 до {last} или None (получено {current})",
        "pt": "current deve ser um inteiro entre 0 e {last}, ou None (recebido {current})",
        "zh-TW": "current 必須是 0..{last} 的整數或 None（收到 {current}）",
    },
    "progress.err.lang": {
        "zh": "lang 必须是非空语种码或 None（收到空字符串）",
        "en": "lang must be a non-empty language code or None (got an empty string)",
        "ja": "lang は空でない言語コードまたは None でなければなりません（空文字列を受信）",
        "ko": "lang은 비어 있지 않은 언어 코드 또는 None이어야 합니다(빈 문자열 받음)",
        "es": "lang debe ser un código de idioma no vacío o None (se recibió una cadena vacía)",
        "fr": "lang doit être un code de langue non vide ou None (chaîne vide reçue)",
        "de": "lang muss ein nicht leerer Sprachcode oder None sein (leere Zeichenkette erhalten)",
        "ru": "lang должно быть непустым кодом языка или None (получена пустая строка)",
        "pt": "lang deve ser um código de idioma não vazio ou None (recebida string vazia)",
        "zh-TW": "lang 必須是非空語種碼或 None（收到空字串）",
    },
    "progress.err.lang_type": {
        "zh": "lang 必须是字符串或 None（收到 {got}）",
        "en": "lang must be a string or None (got {got})",
        "ja": "lang は文字列または None でなければなりません（受信値 {got}）",
        "ko": "lang은 문자열 또는 None이어야 합니다(받은 값 {got})",
        "es": "lang debe ser una cadena o None (recibido {got})",
        "fr": "lang doit être une chaîne ou None (reçu {got})",
        "de": "lang muss eine Zeichenkette oder None sein (erhalten: {got})",
        "ru": "lang должно быть строкой или None (получено {got})",
        "pt": "lang deve ser uma string ou None (recebido {got})",
        "zh-TW": "lang 必須是字串或 None（收到 {got}）",
    },
    "progress.err.width": {
        "zh": "width 必须是正整数（收到 {width}）",
        "en": "width must be a positive integer (got {width})",
        "ja": "width は正の整数でなければなりません（受信値 {width}）",
        "ko": "width는 양의 정수여야 합니다(받은 값 {width})",
        "es": "width debe ser un entero positivo (recibido {width})",
        "fr": "width doit être un entier positif (reçu {width})",
        "de": "width muss eine positive ganze Zahl sein (erhalten: {width})",
        "ru": "width должно быть положительным целым числом (получено {width})",
        "pt": "width deve ser um inteiro positivo (recebido {width})",
        "zh-TW": "width 必須是正整數（收到 {width}）",
    },
}


# ═══════════════════════════════════════════════════════
# 词条与整数比：两个最小的纯函数
# ═══════════════════════════════════════════════════════
def _lang_code() -> str:
    """当前语种；不在预设 10 语种内时回落默认语种（不静默给空串）。"""
    code = _current_lang()
    return code if code in LANGS else DEFAULT_LANG


def _check_lang(lang):
    """四态分开：``None`` 用全局；空串/空白显式拒绝；非字符串拒绝。

    空串几乎总是「配置没读到」，把它当成「明确不指定语种」会掩盖配置故障，
    所以不回落而是抛错；未知但非空的语种码才走宽松回落（见 ``_tr``）。
    """
    if lang is None:
        return None
    if not isinstance(lang, str):
        raise TypeError(_tr("progress.err.lang_type", got=repr(lang)))
    if not lang.strip():
        raise ValueError(_tr("progress.err.lang", lang=DEFAULT_LANG))
    return lang


def _tr(msg, lang=None, **kw):
    """取词条并填占位符。

    第一个形参叫 ``msg``（不是 ``key``）：调用处读起来是「哪条消息」，
    不会与「某个映射的键」混淆。``lang`` 显式给出时优先，便于测试逐语种断言，
    不必修改进程级语言状态；``None`` 才读全局，空串直接判错（见 ``_check_lang``）。
    """
    lang = _check_lang(lang)
    table = MESSAGES[msg]
    code = _lang_code() if lang is None else lang
    text = table.get(code) or table[DEFAULT_LANG]
    return text.format(**kw) if kw else text


def _pct_text(done: int, total: int) -> str:
    """整数百分比：``divmod`` 取商，截断不进位（1/3 -> 33%，不是 33.33%。"""
    pct, _rem = divmod(done * 100, total)
    return "%d%%" % pct


def _pad_left(text: str, cells: int) -> str:
    """按**显示宽度**左补齐；宽度算法来自 ``dw``，本模块不另写。"""
    gap = cells - dw(text)
    return (" " * gap) + text if gap > 0 else text


def _step_label(done: int, total: int, lang=None) -> str:
    return _tr("progress.step", lang=lang, done=done, total=total)


# ═══════════════════════════════════════════════════════
# 校验：三种输入错误各归各类，不互相顶替
# ═══════════════════════════════════════════════════════
def _as_int(field: str, value) -> int:
    """整数校验：``bool`` 是 ``int`` 子类，必须先排除，否则 ``True`` 会变成 1。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(_tr("progress.err.not_int", field=field, got=repr(value)))
    return value


def _validate(done, total, width):
    """返回 ``(done, total, width)``；``total == 0`` 表示总量未知，不算错误。

    这里只拦「调用方写错」的输入（类型不对、负值、``width <= 0``）。
    ``done > total`` 属于运行期数据漂移，不在校验里判死——见 ``_split``。
    """
    d = _as_int("done", done)
    t = _as_int("total", total)
    w = _as_int("width", width)
    if d < 0:
        raise ValueError(_tr("progress.err.negative", field="done", value=d))
    if t < 0:
        raise ValueError(_tr("progress.err.negative", field="total", value=t))
    if w <= 0:
        raise ValueError(_tr("progress.err.width", width=w))
    return d, t, w


def _split(done: int, total: int):
    """返回 ``(参与渲染的 done, 超出量)``。

    ``done > total`` 时不抛异常：显示层不该有能力中断一个已经跑了很久的任务，
    最多显示得难看。这里夹到 ``total``（满格），超出量交给行尾 ``+N`` 标记
    显式暴露，既不静默也不制造异常。
    """
    if total and done > total:
        return total, done - total
    return done, 0


# ═══════════════════════════════════════════════════════
# 条形：确定进度 / 不确定进度
# ═══════════════════════════════════════════════════════
def _bar(done: int, total: int, width: int, phase: int) -> str:
    """返回**恰好 width 个显示格**的条形串。

    确定进度：``divmod(width * done, total)`` 取商做填充格数。整数除法保证
    ``done < total`` 时商严格小于 ``width``——「未完成却显示满格」在算法层面
    不可能发生，不靠事后补丁。
    不确定进度：底色 ``░`` + 长度为 ``run`` 的滚动头 ``▒``；这里**不使用填充
    字形 ``█``**，所以任何 phase 都不会被看成满格。
    """
    if total == 0:
        return _indeterminate(width, phase)
    filled, _rem = divmod(width * done, total)
    return (_FILL * filled) + (_EMPTY * (width - filled))


def _indeterminate(width: int, phase: int) -> str:
    """滚动占位：头在 ``[0, width + run)`` 上循环，越界部分被裁掉。"""
    run = max(1, min(width // 3 or 1, _HEAD_MAX))
    span = width + run
    offset = int(phase) % span if span > 0 else 0
    cells = []
    for i in range(width):
        cells.append(_HEAD if offset <= i < offset + run else _EMPTY)
    return "".join(cells)


# ═══════════════════════════════════════════════════════
# 对外三个渲染函数
# ═══════════════════════════════════════════════════════
def render(done, total, width=24, label=None, phase=0, lang=None) -> str:
    """单行进度文本；**不含换行**，由调用方原地覆写。

    ``label`` 给出时替代默认的「第 N/M 步」；``total == 0`` 时输出不确定样式
    与「总量未知」，不出现百分比。``lang`` 显式优先，``None`` 才用全局语种。
    ``done > total`` 时夹到满格，行尾带 ``+N`` 暴露超出量。
    """
    d, t, w = _validate(done, total, width)
    shown, over = _split(d, t)
    body = _bar(shown, t, w, phase)
    if t == 0:
        tail = label if label is not None else _tr("progress.unknown", lang=lang)
        line = "%s … %s" % (body, tail)
    else:
        tail = label if label is not None else _step_label(shown, t, lang)
        line = "%s %s %s" % (body, _pad_left(_pct_text(shown, t), _PCT_CELLS), tail)
        if shown == t:
            line = "%s %s" % (line, _MARK_OVER if over else _MARK_DONE)
    return line if over == 0 else "%s +%d" % (line, over)


def render_plain(done, total, width=24, label=None, lang=None) -> str:
    """非 TTY / 日志用文本：**固定两行 + 末尾一个换行**。

    第一行读数（百分比 + 步数），第二行条形；顺序固定，同一输入连续调用
    逐字符相同。行契约不钉死，日志里多条进度行就永远对不齐。
    """
    d, t, w = _validate(done, total, width)
    shown, over = _split(d, t)
    body = _bar(shown, t, w, 0)
    if t == 0:
        tail = label if label is not None else _tr("progress.unknown", lang=lang)
        head = "… %s" % tail
    else:
        tail = label if label is not None else _step_label(shown, t, lang)
        head = "%s %s" % (_pad_left(_pct_text(shown, t), _PCT_CELLS), tail)
        if shown == t:
            head = "%s %s" % (head, _MARK_OVER if over else _MARK_DONE)
    if over:
        head = "%s +%d" % (head, over)
    return head + "\n" + body + "\n"


def render_stages(stages, current=None) -> str:
    """阶段条单行文本：``✓`` 已完成、``▶`` 当前、``·`` 未开始。

    ``current=None`` 是「尚未开始」，与 ``0``（正在第一阶段）不同：前者全部
    显示 ``·``，后者第一个显示 ``▶``。``current`` 必须是合法下标，越界抛
    ``ValueError``，非整数抛 ``TypeError``。
    """
    names = list(stages)
    if current is not None:
        if isinstance(current, bool) or not isinstance(current, int):
            raise TypeError(_tr("progress.err.not_int", field="current",
                                got=repr(current)))
        if current < 0 or current >= len(names):
            raise ValueError(_tr("progress.err.current", current=current,
                                 last=len(names) - 1))
    parts = []
    for idx, name in enumerate(names):
        if current is None or idx > current:
            mark = _MARK_TODO
        elif idx < current:
            mark = _MARK_DONE
        else:
            mark = _MARK_CURRENT
        parts.append("%s %s" % (mark, name))
    return _STAGE_SEP.join(parts)
