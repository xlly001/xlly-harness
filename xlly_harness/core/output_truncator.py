# -*- coding: utf-8 -*-
"""输出截断（output_truncator）：保留头尾、从中间省略，并把省略量写进正文。

为什么必须保留尾部
------------------
只截尾的老做法（``text[:limit]``）会把最要命的收尾信息——报错行、退出码、
汇总数字——丢在读者看不见的地方，读者只看到一段正常开头，误以为输出完整。
本模块默认**头尾都留**：头部给上下文，尾部给结论，中间一行省略标记明确告诉
读者「少了多少」。标记里的 N 是**真实省略量**，可按下面的等式当场复算::

    len(head) + len(tail) + omitted == len(original)

三种口径，彼此独立，不混用
--------------------------
1. :func:`truncate_chars`：按**字符数**截，预算单位是码点数（``len``）；
2. :func:`truncate_lines`：按**行数**截，省略标记自己占一行且**计入**行数预算；
3. :func:`truncate_width`：按**终端显示列数**截；CJK / emoji 宽度一律委托
   ``cli/widths.dw``，本模块不重造宽度算法。它报告的省略量仍是**字符数**，
   显示宽度只决定「预算是多少列」。

按字符截出来的结果不保证列宽，按行截出来的结果不保证字符长度。调用方按自己
要守的那条预算选入口，不要把两种口径的读数互相顶替。

完整性保证
----------
* 字符口径不切断**代理对**：U+D800–U+DBFF 必须紧跟 U+DC00–U+DFFF，落刀点
  正好在两者之间时整对让给一侧；
* 行口径不产生**半行**：保留行连同自己的换行符一起带走；原文末行没有换行符
  时，结果末行同样没有（「无换行」本身是事实，不能被补上）；
* 宽度口径按 ``cli.widths.tokens`` 切 token：ANSI 转义序列是原子 token，
  不会出现半个 ``ESC[31m`` 被终端当文字打印；零宽组合附标也不会孤零零地
  落在尾部开头；
* 字符口径的落刀点同样吸附到 token 边界（见下节），不会切出半个转义序列；
  行口径按整行切，序列不含换行，天然满足。

幂等
----
``limit`` 是**返回串的总长度上限**（字符）／**总列数上限**（宽度）／
**总行数上限**（行），省略标记自己也吃预算。所以对已截断结果再截一次时，
结果本来就没超预算，会原样返回，不会叠第二层标记。

``limit`` 的合法性
------------------
负数 -> ``ValueError``；``bool``、浮点、字符串（含 ``"100"``）、``None`` ->
``TypeError``。**不做静默强转**——``int("100")`` 这类宽容转换会让调用方把
「用户填的配置字符串」直接漏进截断预算，错得无声无息。``0`` 是合法整数，但
放不下「头 + 尾 + 单行标记」，对非空文本抛 ``ValueError``：宁可报错，也不
假装截断（假装截断正是本模块要消灭的失败模式）。

预算单位与报告单位不可互换
--------------------------
``truncate_width`` 的 ``limit_cols`` 单位是**显示列**，而它报告的 ``omitted``
单位是**字符**。二者不可互换：60 列的预算不等于「留 60 个字符」，反过来也不
成立。``TruncatedText.unit`` 记录该入口的**预算口径**（``char`` / ``line`` /
``col``），``TruncatedText.omitted_unit`` 记录 ``omitted`` 的口径（宽度入口为
``char``）。取数前先看这两个字段，不要把列数当字符数，也不要把字符数当列数。

SGR 颜色与转义序列（三个口径都管）
----------------------------------
终端输出常带 SGR 颜色。实测（Windows 本机）：字符口径按码点切，会把
``ESC[31m`` 拦腰切成 ``'\\x1b[3'``，尾部还可能以 ``'[31m'`` 这种残片开头——
终端遇到半个 CSI 会把后面的可见字符当参数吞掉，屏幕直接少字。所以三个口径
统一守两条规矩：

1. **不切半个序列**。字符口径落刀后把切点吸附到 ``cli.widths.tokens`` 的
   token 边界：头部切点退回序列起点，尾部起点前移到序列终点；两种都只会更短，
   不会撑破预算。行口径按整行切，转义序列不含换行，天然不会切半个。
2. **段末收口颜色**。头段停在「红色还开着」时，省略标记和尾段会继承红色，
   读者容易把「被截断」误读成「这段出错了」。三个口径都在段末扫描 SGR 状态，
   非默认就补 ``ESC[0m``：字符 / 宽度补在段内容之后，行口径补在末行换行符
   **之前**（免得复位落在标记行行首）。

注入的复位是**零宽装饰**：不计入 ``omitted``、不占列宽、不占行数。因此
``dw(结果) <= limit_cols``、``len(head) + len(tail) + omitted ==
len(original)``（head/tail 取源文片段）两条等式都仍然成立；复算时把注入的
复位从 head/tail 末尾剔掉即可。

字符口径的预算守恒（补复位不能超预算）
--------------------------------------
一个复位是 4 个字符，会打破 ``len(结果) <= limit``。本模块不靠「差不多」：
原文含转义引子时，预算**先扣 ``2 * 4 = 8`` 个字符**（头尾各预留一个复位），
再按比例分给头尾；没用到的预留会让结果比 ``limit`` 短一点。代价是含转义
文本的最小 ``limit`` 比纯文本高 8，换来的是这条守恒在结构上仍然成立，而不是
靠调用方自觉。``omitted`` 仍只用**不含复位**的头尾长度计算，注入的复位不污染
「省略了几个字」这个账。行口径按行预算，复位不占行，所以不扣预留。

尾段颜色不继承原文上文
----------------------
尾段是原文中段之后截下来的一段，它原本的颜色可能来自**被省略的那段**里的开色
指令。本模块**不还原**这条上文继承：尾段从头按自身出现的 SGR 计算，不会「凭空」
沿用被省略中段的颜色。需要跨段保持颜色的调用方，应在截断前把颜色边界对齐到
切点，或改用不截断的展示路径。字符 / 行口径只做**序列边界**与**段末收口**，
不做跨段颜色还原。

不脱敏
------
本模块只负责长度，**不脱敏、不改写内容**。敏感信息打码是上游
``core/secret_redactor.py`` 的职责，这里不重复实现，也不会因为「看起来像
密钥」就替换原文。

用户可见文案走 i18n key ``core.output_truncator.chars`` /
``core.output_truncator.lines``。[S1 2026-11-15] 两个 key 已正式并入
``i18n._MESSAGES``（zh/en）与 ``i18n_data/{ja,ko,es,fr,de,ru,pt,zh_tw}.py``，
本模块的 10 语种兜底表只在 i18n 不可用时生效；两处文案必须逐字一致。

零第三方依赖；无平台分支；不写盘、不打印；除 i18n 的当前语言外不读环境变量。
"""
from __future__ import annotations

import re
import unicodedata

__all__ = [
    "TruncatedText",
    "truncate_chars",
    "truncate_lines",
    "truncate_width",
    "marker_text",
    "UNIT_CHAR",
    "UNIT_LINE",
    "UNIT_COL",
]

#: 省略量口径：字符 / 行。
UNIT_CHAR = "char"
UNIT_LINE = "line"

#: 预算口径：字符 / 行 / 显示列。宽度入口的 ``unit`` 是 ``col``，
#: 但它的 ``omitted_unit`` 仍是 ``char``——预算单位与报告单位不可互换。
UNIT_COL = "col"

#: 默认头尾各留内容预算的 40%（合计 80%，余下的 20% 用来吸收标记自身的长度）。
DEFAULT_HEAD_RATIO = 0.4
DEFAULT_TAIL_RATIO = 0.4

_KEYS = {
    UNIT_CHAR: "core.output_truncator.chars",
    UNIT_LINE: "core.output_truncator.lines",
}

#: 本模块 zh/en 兜底 + 另外 8 个语种，占位符统一为 ``{n}``。
#: 正式词条并入 ``i18n._MESSAGES`` 后由 ``t()`` 优先命中，本表只作兜底。
_FALLBACK = {
    "core.output_truncator.chars": {
        "zh": "…（此处省略 {n} 字符）…",
        "en": "… ({n} characters omitted here) …",
        "ja": "…（ここで {n} 文字を省略）…",
        "ko": "…(여기서 {n}자 생략)…",
        "es": "… (se omiten {n} caracteres aquí) …",
        "fr": "… ({n} caractères omis ici) …",
        "de": "… ({n} Zeichen hier ausgelassen) …",
        "ru": "… (здесь пропущено символов: {n}) …",
        "pt": "… ({n} caracteres omitidos aqui) …",
        "zh-TW": "…（此處省略 {n} 字元）…",
    },
    "core.output_truncator.lines": {
        "zh": "…（此处省略 {n} 行）…",
        "en": "… ({n} lines omitted here) …",
        "ja": "…（ここで {n} 行を省略）…",
        "ko": "…(여기서 {n}행 생략)…",
        "es": "… (se omiten {n} líneas aquí) …",
        "fr": "… ({n} lignes omises ici) …",
        "de": "… ({n} Zeilen hier ausgelassen) …",
        "ru": "… (здесь пропущено строк: {n}) …",
        "pt": "… ({n} linhas omitidas aqui) …",
        "zh-TW": "…（此處省略 {n} 行）…",
    },
}


# ── i18n ──────────────────────────────────────────────────────

def _current_lang():
    """当前界面语言；i18n 不可用时退回 zh（不抛，不拖垮截断）。"""
    try:
        from ..i18n import current
        return current() or "zh"
    except Exception:                  # noqa: BLE001 - i18n 故障不能拖垮截断
        return "zh"


def _msg(msg_key, **kw):
    """取文案；正式 key 未合并时退回本模块兜底表，绝不返回裸 key。

    注意第一个形参**不叫** ``key``：``t(key, **kw)`` 的占位符若也叫 ``key``，
    会撞成 ``got multiple values for argument 'key'``（本项目已踩过两次）。
    """
    text = None
    try:
        from ..i18n import t
        got = t(msg_key, **kw)
        if got and got != msg_key:
            text = got
    except Exception:                  # noqa: BLE001 - i18n 故障不能拖垮截断
        text = None
    if text is None:
        lang = _current_lang()
        item = _FALLBACK.get(msg_key) or {}
        text = item.get(lang) or item.get("en") or item.get("zh") or msg_key
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text


def marker_text(unit, omitted):
    """生成单行省略标记（不含换行符）。``unit`` 为 ``"char"`` / ``"line"``。"""
    msg_key = _KEYS.get(unit)
    if msg_key is None:
        raise ValueError("未知省略口径：%r（只支持 %s）"
                         % (unit, " / ".join(_KEYS)))
    if isinstance(omitted, bool) or not isinstance(omitted, int):
        raise TypeError("omitted 必须是 int，收到 %s" % type(omitted).__name__)
    if omitted < 0:
        raise ValueError("omitted 不能为负数：%d" % omitted)
    return _msg(msg_key, n=omitted)


# ── 结果对象 ──────────────────────────────────────────────────

class TruncatedText(str):
    """截断结果：本身是 ``str``，另带省略量指标，便于复算与会话记账。

    * ``unit``：该入口的**预算口径**——``char`` / ``line`` / ``col``；
    * ``omitted_unit``：``omitted`` 的**报告口径**——宽度入口为 ``char``；
    * ``original_units`` / ``kept_units``：与 ``unit`` 同口径的总量/保留量。

    宽度入口下 ``unit == "col"`` 而 ``omitted_unit == "char"``，两者**不可
    互换**，这正是「列预算不等于字符预算」的可判依据。额外指标只挂在**顶层
    结果对象**上；切片、拼接、格式化都会得到普通 ``str``，不再携带这些属性
    （``str`` 的运算不传播子类属性）。
    """

    __slots__ = ("omitted", "unit", "omitted_unit", "original_units",
                 "kept_units", "marker")

    def __new__(cls, text, omitted=0, unit=UNIT_CHAR, original_units=None,
                kept_units=None, marker="", omitted_unit=None):
        obj = super().__new__(cls, text)
        obj.omitted = int(omitted)
        obj.unit = str(unit)
        obj.omitted_unit = obj.unit if omitted_unit is None else str(omitted_unit)
        obj.original_units = len(text) if original_units is None \
            else int(original_units)
        obj.kept_units = len(text) if kept_units is None else int(kept_units)
        obj.marker = str(marker)
        return obj

    @property
    def truncated(self):
        """是否真的发生了省略（未超预算时为 ``False``）。"""
        return self.omitted > 0


# ── 参数校验 ──────────────────────────────────────────────────

def _require_text(text):
    if not isinstance(text, str):
        raise TypeError("text 必须是 str，收到 %s" % type(text).__name__)
    return text


def _check_limit(value, name):
    """``bool`` / 浮点 / 字符串一律拒绝，不做静默强转。"""
    if isinstance(value, bool):
        raise TypeError("%s 必须是 int，bool 不接受" % name)
    if not isinstance(value, int):
        raise TypeError("%s 必须是 int，收到 %s" % (name, type(value).__name__))
    if value < 0:
        raise ValueError("%s 不能为负数：%d" % (name, value))
    return value


def _check_ratio(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("%s 必须是 0~1 的数值，收到 %s"
                        % (name, type(value).__name__))
    ratio = float(value)
    if ratio < 0.0 or ratio > 1.0:
        raise ValueError("%s 必须在 0~1 之间：%r" % (name, value))
    return ratio


def _check_ratios(head_ratio, tail_ratio):
    head = _check_ratio(head_ratio, "head_ratio")
    tail = _check_ratio(tail_ratio, "tail_ratio")
    if head + tail <= 0.0:
        raise ValueError("head_ratio 与 tail_ratio 不能同时为 0（头尾都不留）")
    if head + tail > 1.0:
        raise ValueError("head_ratio + tail_ratio 不能超过 1：%r + %r"
                         % (head_ratio, tail_ratio))
    return head, tail


def _check_marker(marker):
    """自定义标记必须是单行非空字符串；含换行会破坏「标记占一行」的契约。"""
    if marker is None:
        return None
    if not isinstance(marker, str):
        raise TypeError("marker 必须是 str，收到 %s" % type(marker).__name__)
    if not marker:
        raise ValueError("marker 不能为空串")
    if "\n" in marker or "\r" in marker:
        raise ValueError("marker 必须单行：省略标记占用一整行，不能自带换行")
    return marker


def _too_small(name, value, need):
    """预算连「头 + 尾 + 单行标记」都放不下时明确报错，不假装截断。"""
    raise ValueError("%s=%d 太小：至少需要 %d（头尾各留一点 + 一行省略标记）"
                     % (name, value, need))


# ── 预算分配 / 边界 ───────────────────────────────────────────

def _share(budget, ratio):
    """按比例分预算；比例为正时至少分到 1，避免「留了头但一个字符都没留」。"""
    if ratio <= 0.0:
        return 0
    return max(1, int(budget * ratio))


def _split_budget(budget, head_ratio, tail_ratio):
    head = _share(budget, head_ratio)
    tail = _share(budget, tail_ratio)
    if head > budget:
        head = budget
    if head + tail > budget:
        tail = max(0, budget - head)
    return head, tail


def _detect_eol(text):
    """省略标记那一行跟随原文换行风格：有 ``\\r\\n`` 就用 ``\\r\\n``。"""
    pos = text.find("\n")
    if pos > 0 and text[pos - 1] == "\r":
        return "\r\n"
    return "\n"


def _line_eol(line):
    if line.endswith("\r\n"):
        return "\r\n"
    if line.endswith("\n"):
        return "\n"
    return ""


def _first_eol(lines):
    for line in lines:
        eol = _line_eol(line)
        if eol:
            return eol
    return "\n"


def _is_high(ch):
    return 0xD800 <= ord(ch) <= 0xDBFF


def _is_low(ch):
    return 0xDC00 <= ord(ch) <= 0xDFFF


def _safe_head_end(text, end):
    """落刀点若在高位/低位代理之间，整对让给省略区（不切断代理对）。"""
    if end <= 0 or end >= len(text):
        return max(0, min(end, len(text)))
    if _is_high(text[end - 1]) and _is_low(text[end]):
        return end - 1
    return end


def _safe_tail_len(text, length):
    """尾部起点落在代理对中间时，丢掉低位那半，保证尾部不以半个字符开头。"""
    if length <= 0:
        return 0
    start = len(text) - length
    if 0 < start < len(text) and _is_high(text[start - 1]) and _is_low(text[start]):
        return length - 1
    return length


#: 8 位 C1 引子（部分终端 / 日志回放里会见到），与 ``cli.widths`` 同口径。
_C1_LEADS = ("\x90", "\x98", "\x9b", "\x9c", "\x9d", "\x9e", "\x9f")


def _has_escape(text):
    """是否含可能被切点劈开的转义引子（ESC 或 8 位 C1）。"""
    if "\x1b" in text:
        return True
    return any(lead in text for lead in _C1_LEADS)


def _escape_spans(text):
    """转义序列在原文中的 ``[start, end)`` 区间；无转义时返回空表。

    边界判定一律走 ``cli.widths.tokens``（它内部用全仓库唯一的 ``seq_end``），
    本模块不另写正则，也不复制序列识别规则。

    这里的边界是**宽容口径**，严格判据（ECMA-48）在测试里独立实现；两者只在
    「序列已被非法字节中止」时分歧，而宽容区间只会**更大**：能拿到终止字节的
    完整 CSI，两者起止完全相同；拿不到终止字节的畸形前缀，严格口径本就没有
    「完整区间」可谈。所以把切点吸附到这里，不会劈开任何严格意义上的完整序列
    （见测试 ``AnsiBoundaryTest.test_13_lenient_span_covers_strict_complete``）。
    """
    if not _has_escape(text):
        return []
    _dw, tokens = _width_tools()
    spans = []
    pos = 0
    for is_escape, tok in tokens(text):
        if is_escape:
            spans.append((pos, pos + len(tok)))
        pos += len(tok)
    return spans


def _snap_head_out(spans, end):
    """头部落刀点落在序列内部时退回序列起点（只减不增，不会撑破预算）。"""
    for start, stop in spans:
        if start < end < stop:
            return start
    return end


def _snap_tail_out(spans, start):
    """尾部起点落在序列内部时前移到序列终点（丢掉残片，只减不增）。"""
    for inner_start, stop in spans:
        if inner_start < start < stop:
            return stop
    return start


def _close_sgr(text):
    """段末仍有未闭合 SGR 时补复位；行口径把复位插在末行换行符之前。"""
    if not text or not _sgr_state_after(text):
        return text
    if text.endswith("\r\n"):
        return text[:-2] + _SGR_RESET + "\r\n"
    if text.endswith("\n"):
        return text[:-1] + _SGR_RESET + "\n"
    return text + _SGR_RESET


# ── 字符口径 ──────────────────────────────────────────────────

def truncate_chars(text, limit, *, head_ratio=DEFAULT_HEAD_RATIO,
                   tail_ratio=DEFAULT_TAIL_RATIO, marker=None):
    """按字符数截断：保留头尾，中间一行省略标记，``len(结果) <= limit``。

    ``limit`` 单位是码点数（``len``），与显示宽度无关；CJK 文本请改用
    :func:`truncate_width`。``omitted`` 由 ``len(original) - len(head) -
    len(tail)`` 得出，真实可复算，不按预算反推。

    含转义序列时：落刀点吸附到序列边界（不切半个 CSI），段末补 ``ESC[0m``
    收口颜色，并先从预算里扣掉两个复位的额度。复位与预留都算在 ``limit`` 内，
    所以 ``len(结果) <= limit`` 仍然成立（见模块头「字符口径的预算守恒」）。

    尾段可能**整段塌空**：尾部预算若整段落在文末的转义序列内，前移吸附会把
    尾段推到序列终点（也就是原文末尾），此时 ``raw_tail`` 为空、结果只剩头段
    与标记。丢掉的是颜色指令、没有可见字符，这是有意行为，不是少截了一段。
    """
    text = _require_text(text)
    limit = _check_limit(limit, "limit")
    head_ratio, tail_ratio = _check_ratios(head_ratio, tail_ratio)
    custom = _check_marker(marker)

    total = len(text)
    if total <= limit:
        return TruncatedText(text, 0, UNIT_CHAR, total, total)

    eol = _detect_eol(text)
    # 先用「省略量上界 = 全文长度」估标记：位数只多不少，保证结果不超预算。
    estimate = custom if custom is not None else marker_text(UNIT_CHAR, total)
    block = eol + estimate + eol
    # 含转义时头尾各预留一个复位；没用到的预留只让结果更短，不会超预算。
    reserve = 2 * len(_SGR_RESET) if _has_escape(text) else 0
    budget = limit - len(block) - reserve
    if budget < 2:
        _too_small("limit", limit, len(block) + reserve + 2)

    head_n, tail_n = _split_budget(budget, head_ratio, tail_ratio)
    head_n = _safe_head_end(text, head_n)
    tail_n = _safe_tail_len(text, tail_n)
    spans = _escape_spans(text)
    head_n = _snap_head_out(spans, head_n)
    tail_start = _snap_tail_out(spans, total - tail_n)
    raw_head = text[:head_n]
    raw_tail = text[tail_start:]

    omitted = total - len(raw_head) - len(raw_tail)
    mark = custom if custom is not None else marker_text(UNIT_CHAR, omitted)
    head = _close_sgr(raw_head)
    tail = _close_sgr(raw_tail)
    result = head + eol + mark + eol + tail
    return TruncatedText(result, omitted, UNIT_CHAR, total,
                         len(raw_head) + len(raw_tail), mark)


# ── 行口径 ────────────────────────────────────────────────────

def truncate_lines(text, limit, *, head_ratio=DEFAULT_HEAD_RATIO,
                   tail_ratio=DEFAULT_TAIL_RATIO, marker=None):
    """按行数截断：省略标记自己占**一行且计入** ``limit``，结果行数 ≤ ``limit``。

    行以 :meth:`str.splitlines` 为口径：末行带不带换行符都算一行；末尾的换行
    只是终止符，不额外造一个空行。``omitted`` = 原行数 − 保留行数，因此
    ``omitted == 原行数 − (结果行数 − 1)``，不会出现「说省 5 行、实际省 6 行」。

    含 SGR 时：头段在标记行之前收口、尾段在末行收口；复位零宽、不含换行，
    所以行数与 ``omitted`` 都不受影响。
    """
    text = _require_text(text)
    limit = _check_limit(limit, "limit")
    head_ratio, tail_ratio = _check_ratios(head_ratio, tail_ratio)
    custom = _check_marker(marker)

    if not text:
        return TruncatedText("", 0, UNIT_LINE, 0, 0)

    raw = text.splitlines(keepends=True)
    total = len(raw)
    if total <= limit:
        return TruncatedText(text, 0, UNIT_LINE, total, total)

    if limit < 3:
        _too_small("limit", limit, 3)
    budget = limit - 1                     # 标记占掉一行
    head_n, tail_n = _split_budget(budget, head_ratio, tail_ratio)
    while head_n + tail_n >= total and tail_n > 0:
        tail_n -= 1
    while head_n + tail_n >= total and head_n > 0:
        head_n -= 1

    head = raw[:head_n]
    tail = raw[total - tail_n:] if tail_n else []
    omitted = total - len(head) - len(tail)
    mark = custom if custom is not None else marker_text(UNIT_LINE, omitted)
    # 头部末行的换行符原样作为标记行的终止符（CRLF 不被悄悄改成 LF）。
    eol = _line_eol(head[-1]) if head else _first_eol(raw)
    # 复位零宽且不含换行：插在末行换行符之前，行数与 omitted 都不受影响。
    result = _close_sgr("".join(head)) + mark + eol + _close_sgr("".join(tail))
    return TruncatedText(result, omitted, UNIT_LINE, total,
                         len(head) + len(tail), mark)


# ── 显示宽度口径 ──────────────────────────────────────────────

def _width_tools():
    """延迟导入宽度事实源：本模块不复制 ``dw`` 的算法，也不在顶层拉 cli。"""
    from ..cli.widths import dw, tokens
    return dw, tokens


def _width_head_end(toks, budget, dw):
    """从头取 token 直到再加一个就超列；零宽 token（转义序列）白拿。"""
    used = 0
    end = 0
    for index, tok in enumerate(toks):
        width = dw(tok[1])
        if used + width > budget:
            break
        used += width
        end = index + 1
    return end


def _width_tail_start(toks, budget, dw):
    """从尾往回取 token，返回尾部起点下标。"""
    used = 0
    start = len(toks)
    for index in range(len(toks) - 1, -1, -1):
        width = dw(toks[index][1])
        if used + width > budget:
            break
        used += width
        start = index
    return start


def _cuts_surrogate_pair(toks, index):
    """``toks[index-1]`` 是高位、``toks[index]`` 是低位时，落刀切断了代理对。"""
    if index <= 0 or index >= len(toks):
        return False
    left, right = toks[index - 1], toks[index]
    if left[0] or right[0] or len(left[1]) != 1 or len(right[1]) != 1:
        return False
    return _is_high(left[1]) and _is_low(right[1])


def _is_combining_tok(tok):
    return (not tok[0]) and len(tok[1]) == 1 and bool(unicodedata.combining(tok[1]))


# ── SGR 颜色状态 ──────────────────────────────────────────────

#: 复位序列；零宽，作为装饰注入，不计入 ``omitted``、不占列宽。
_SGR_RESET = "\x1b[0m"

_SGR_RE = re.compile(r"\x1b\[([0-9;:]*)m")

#: 开启类 SGR 码 -> 属性名（粗粒度但互相独立，关一个不影响另一个）。
_ATTR_ON = {
    1: "bold", 2: "dim", 3: "italic", 4: "underline", 5: "blink",
    6: "blink", 7: "reverse", 8: "conceal", 9: "strike",
    51: "frame", 52: "encircle", 53: "overline",
}

#: 关闭类 SGR 码 -> 要撤掉的属性名。
_ATTR_OFF = {
    21: ("bold",), 22: ("bold", "dim"), 23: ("italic",),
    24: ("underline",), 25: ("blink",), 27: ("reverse",),
    28: ("conceal",), 29: ("strike",),
    54: ("frame", "encircle"), 55: ("overline",),
}


def _sgr_params(body):
    """SGR 参数串 -> 整数列表；空参数按 0（复位）处理，``4:3`` 取 4。"""
    if not body:
        return [0]
    params = []
    for part in body.split(";"):
        lead = part.split(":", 1)[0]
        if not lead:
            params.append(0)
            continue
        try:
            params.append(int(lead))
        except ValueError:
            params.append(0)
    return params


def _sgr_state_after(text):
    """扫描 ``text`` 的全部 SGR，返回末尾是否仍处于**非默认**颜色/属性状态。

    这不是给屏幕看的渲染器，只回答一个是非题：这段文字结束时，终端里是否
    还留着没关掉的颜色或属性。判断「够不够」的原则是宁可多补一次复位，
    不可漏补——漏补会把颜色泄漏到后续输出。
    """
    fg = False
    bg = False
    attrs = set()
    for match in _SGR_RE.finditer(text):
        codes = _sgr_params(match.group(1))
        index = 0
        while index < len(codes):
            code = codes[index]
            if code == 0:
                fg = bg = False
                attrs.clear()
            elif code in _ATTR_ON:
                attrs.add(_ATTR_ON[code])
            elif code in _ATTR_OFF:
                for name in _ATTR_OFF[code]:
                    attrs.discard(name)
            elif 30 <= code <= 37 or 90 <= code <= 97:
                fg = True
            elif code == 39:
                fg = False
            elif 40 <= code <= 47 or 100 <= code <= 107:
                bg = True
            elif code == 49:
                bg = False
            elif code in (38, 48):
                # 扩展色 38;5;n / 38;2;r;g;b：跳过其参数，别把 n/r/g/b 当属性码。
                if index + 1 < len(codes):
                    mode = codes[index + 1]
                    if mode == 5:
                        index += 2
                    elif mode == 2:
                        index += 4
                    else:
                        index += 1
                if code == 38:
                    fg = True
                else:
                    bg = True
            index += 1
    return bool(fg or bg or attrs)


def truncate_width(text, limit_cols, *, head_ratio=DEFAULT_HEAD_RATIO,
                   tail_ratio=DEFAULT_TAIL_RATIO, marker=None):
    """按终端显示列数截断：``dw(结果) <= limit_cols``，省略量仍按字符报告。

    CJK 与 emoji 的宽度全部委托 ``cli/widths.dw``（按字素簇计量）；本模块只
    负责预算分配与切点。切点落在 token 边界，ANSI 转义序列不会被拦腰截断。

    SGR 颜色按段收口：头段若停在「颜色还开着」的位置，在标记之前补复位；尾段
    按自身内容从默认状态起算，段末仍开着颜色时在整段末尾补复位。注入的复位
    零宽、不计入 ``omitted``。因此本入口 ``unit == "col"`` 而
    ``omitted_unit == "char"``——**预算单位是列，报告单位是字符，两者不可互换**。
    """
    text = _require_text(text)
    limit_cols = _check_limit(limit_cols, "limit_cols")
    head_ratio, tail_ratio = _check_ratios(head_ratio, tail_ratio)
    custom = _check_marker(marker)
    dw, tokens = _width_tools()

    total = len(text)
    total_cols = dw(text)
    if total_cols <= limit_cols:
        return TruncatedText(text, 0, UNIT_COL, total_cols, total_cols,
                             "", UNIT_CHAR)

    eol = _detect_eol(text)
    estimate = custom if custom is not None else marker_text(UNIT_CHAR, total)
    block = eol + estimate + eol
    quota = limit_cols - dw(block)
    if quota < 2:
        _too_small("limit_cols", limit_cols, dw(block) + 2)

    toks = tokens(text)
    head_cols, tail_cols = _split_budget(quota, head_ratio, tail_ratio)
    head_end = _width_head_end(toks, head_cols, dw)
    tail_start = _width_tail_start(toks, tail_cols, dw)

    if _cuts_surrogate_pair(toks, head_end):
        head_end -= 1
    if _cuts_surrogate_pair(toks, tail_start):
        tail_start += 1
    # 零宽组合附标：尾部不以它开头（否则尾部第一个「字符」是半个字素）。
    while tail_start < len(toks) and _is_combining_tok(toks[tail_start]):
        tail_start += 1
    # 头部若停在附标之前，把零宽附标并进头部（不花列宽预算）。
    while head_end < tail_start and _is_combining_tok(toks[head_end]):
        head_end += 1
    if head_end > tail_start:
        tail_start = head_end

    raw_head = "".join(tok for _escape, tok in toks[:head_end])
    raw_tail = "".join(tok for _escape, tok in toks[tail_start:])
    # 省略量按源文片段算，注入的复位不能进这条账。
    omitted = total - len(raw_head) - len(raw_tail)
    # SGR 收口：头段在标记前闭合；尾段从默认态起算，段末闭合。
    head = raw_head + (_SGR_RESET if _sgr_state_after(raw_head) else "")
    tail = raw_tail + (_SGR_RESET if _sgr_state_after(raw_tail) else "")
    mark = custom if custom is not None else marker_text(UNIT_CHAR, omitted)
    result = head + eol + mark + eol + tail
    kept_cols = dw(raw_head) + dw(raw_tail)
    return TruncatedText(result, omitted, UNIT_COL, total_cols, kept_cols,
                         mark, UNIT_CHAR)
