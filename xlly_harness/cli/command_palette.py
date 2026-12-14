# -*- coding: utf-8 -*-
"""命令面板：模糊匹配 + 键盘优先 + 可解释排序（纯标准库，四端可跑）。

职责边界
--------
本模块只做「命令面板」这一件事，不接管 TUI 的按键循环，也不注册任何命令：

1. :func:`fuzzy_match` —— 单条文本的大小写不敏感子序列匹配，返回命中下标、
   排序依据（``prefix`` / ``consecutive`` / ``scattered``）与可复算的分数；
2. :func:`rank` —— 多条命令按分数排序，分数相同按「起点更靠前 → 文本更短 →
   原始顺序」稳定决胜，保证同一输入永远同一顺序；
3. :class:`PaletteState` —— 纯状态机：输入过滤、上下移动（循环）、Enter 执行、
   Esc 取消、退格。**没有任何鼠标入口**，全部交互由 :meth:`handle_key` 驱动；
4. :func:`render` —— 状态 → 文本帧的纯函数，命中字符高亮，选中行只叠背景。

排序依据（可解释）
------------------
三层，严格有序：``prefix``（查询串就是文本前缀）> ``consecutive``（查询串在
文本中连续出现）> ``scattered``（查询字符散落命中）。分数公式固定：
``基数 - 起点×12 - 间隙×8 + 相邻对×10``，基数分别为 3000 / 2000 / 1000。
相邻对加分最多 ``(len(q)-1)*10``，永远越不过层级差（最小层级差 1000），
因此「前缀命中 > 连续命中 > 字符散落」不是经验值，而是可断言的算术事实。

选中态不变量
------------
选中行必须走 :func:`xlly_harness.cli.tui_roles.focus`——它只叠背景 SGR，
前景与属性一个字节都不改，和 TUI 其它面板同一条契约。本模块把这条契约
做成可执行断言 :func:`check_selection_invariant`，测试与后续接线都可直接调用。
无色档（``level() == "none"``）下 ``focus`` 会把行首空格换成聚焦字形，这是
既有单色降级行为，不属于「改前景」。

i18n
----
面板自身的提示 / 空状态 / 快捷键说明 / 排序依据文案全部走 i18n key
（``I18N_ENTRIES`` 是随模块交付的词条块，10 个预设语种齐全）；**本轮不改**
``xlly_harness/i18n.py`` 与 ``i18n_data/*``，调用方可注入 ``t``，缺省用
:func:`translate`（按当前语种取词条块，缺语种回落 ``zh``，缺 key 返回 key
本身，绝不返回空串）。
"""
from __future__ import annotations

import re
from collections import namedtuple

from . import tui_roles as R
from . import ui_spec as U

__all__ = [
    "Command", "Match", "KeyResult", "PaletteState",
    "TIERS", "TIER_BASE", "KEY_ALIASES", "I18N_ENTRIES",
    "fuzzy_match", "rank", "highlight_spans", "render_title",
    "render", "reason_key", "translate", "i18n_keys",
    "missing_translations", "check_selection_invariant",
]

# ═══════════════════════════════════════════════════════
# 一、i18n 词条块（待并入 i18n_data；本轮不改语种文件）
# ═══════════════════════════════════════════════════════
#: key -> {lang: text}；语种集合与 ``xlly_harness.i18n.LANGS`` 完全一致。
I18N_ENTRIES = {
    'palette.title': {
        "zh": '命令面板', "en": 'Command palette',
        "ja": 'コマンドパレット', "ko": '명령 팔레트',
        "es": 'Paleta de comandos', "fr": 'Palette de commandes',
        "de": 'Befehlspalette', "ru": 'Палитра команд',
        "pt": 'Paleta de comandos', "zh-TW": '指令面板',
    },
    'palette.prompt': {
        "zh": '命令', "en": 'Command', "ja": 'コマンド', "ko": '명령',
        "es": 'Comando', "fr": 'Commande', "de": 'Befehl',
        "ru": 'Команда', "pt": 'Comando', "zh-TW": '指令',
    },
    'palette.empty': {
        "zh": '没有匹配的命令', "en": 'No matching commands',
        "ja": '一致するコマンドがありません', "ko": '일치하는 명령이 없습니다',
        "es": 'No hay comandos coincidentes',
        "fr": 'Aucune commande correspondante',
        "de": 'Keine passenden Befehle', "ru": 'Нет подходящих команд',
        "pt": 'Nenhum comando correspondente', "zh-TW": '沒有符合的指令',
    },
    'palette.hint': {
        "zh": '↑↓ 选择 · Enter 执行 · Esc 取消 · 输入即过滤',
        "en": '↑↓ select · Enter run · Esc cancel · typing filters',
        "ja": '↑↓ 選択 · Enter 実行 · Esc キャンセル · 入力で絞り込み',
        "ko": '↑↓ 선택 · Enter 실행 · Esc 취소 · 입력 시 필터링',
        "es": '↑↓ seleccionar · Enter ejecutar · Esc cancelar · escribir filtra',
        "fr": '↑↓ sélectionner · Entrée exécuter · Échap annuler · la saisie filtre',
        "de": '↑↓ auswählen · Enter ausführen · Esc abbrechen · Eingabe filtert',
        "ru": '↑↓ выбор · Enter выполнить · Esc отмена · ввод фильтрует',
        "pt": '↑↓ selecionar · Enter executar · Esc cancelar · digitar filtra',
        "zh-TW": '↑↓ 選擇 · Enter 執行 · Esc 取消 · 輸入即篩選',
    },
    'palette.rank.all': {
        "zh": '全部', "en": 'All', "ja": 'すべて', "ko": '전체',
        "es": 'Todos', "fr": 'Tout', "de": 'Alle', "ru": 'Все',
        "pt": 'Todos', "zh-TW": '全部',
    },
    'palette.rank.prefix': {
        "zh": '前缀命中', "en": 'prefix hit', "ja": '前方一致',
        "ko": '접두 일치', "es": 'coincidencia de prefijo',
        "fr": 'correspondance en préfixe', "de": 'Präfix-Treffer',
        "ru": 'совпадение с начала', "pt": 'correspondência de prefixo',
        "zh-TW": '前綴命中',
    },
    'palette.rank.consecutive': {
        "zh": '连续命中', "en": 'consecutive hit', "ja": '連続一致',
        "ko": '연속 일치', "es": 'coincidencia consecutiva',
        "fr": 'correspondance consécutive', "de": 'aufeinanderfolgender Treffer',
        "ru": 'последовательное совпадение', "pt": 'correspondência consecutiva',
        "zh-TW": '連續命中',
    },
    'palette.rank.scattered': {
        "zh": '字符散落', "en": 'scattered characters', "ja": '文字が離れている',
        "ko": '문자 분산', "es": 'caracteres dispersos',
        "fr": 'caractères dispersés', "de": 'verstreute Zeichen',
        "ru": 'разрозненные символы', "pt": 'caracteres dispersos',
        "zh-TW": '字元散落',
    },
    'palette.reason': {
        "zh": '排序依据：{reason}（得分 {score}）',
        "en": 'Ranked by: {reason} (score {score})',
        "ja": '並び順の根拠：{reason}（スコア {score}）',
        "ko": '정렬 근거: {reason} (점수 {score})',
        "es": 'Criterio: {reason} (puntuación {score})',
        "fr": 'Trié par : {reason} (score {score})',
        "de": 'Sortiert nach: {reason} (Punktzahl {score})',
        "ru": 'Основание сортировки: {reason} (балл {score})',
        "pt": 'Classificado por: {reason} (pontuação {score})',
        "zh-TW": '排序依據：{reason}（分數 {score}）',
    },
}


def _langs():
    """预设语种顺序；从 i18n 底座取，取不到时退到 zh/en（不新增第二份清单）。"""
    try:
        from ..i18n import LANGS as _L
        return tuple(_L)
    except Exception:                                    # noqa: BLE001
        return ("zh", "en")


def _current_lang():
    try:
        from ..i18n import current as _cur
        return _cur()
    except Exception:                                    # noqa: BLE001
        return "zh"


def translate(key, **kw):
    """按当前语种取词条块文案；缺语种回落 zh，缺 key 返回 key 本身。"""
    entry = I18N_ENTRIES.get(str(key))
    if not entry:
        return str(key)
    text = entry.get(_current_lang()) or entry.get("zh") or str(key)
    if kw:
        try:
            return text.format(**kw)
        except (KeyError, IndexError, ValueError):
            return text
    return text


def i18n_keys():
    """本模块需要的全部 i18n key（供合并清单 / 覆盖测试使用）。"""
    return tuple(I18N_ENTRIES)


def missing_translations():
    """``{key: [缺语种]}``；空 dict = 10 个预设语种全部齐全。"""
    langs = _langs()
    out = {}
    for key, entry in I18N_ENTRIES.items():
        miss = [lang for lang in langs if not str(entry.get(lang) or "").strip()]
        if miss:
            out[key] = miss
    return out


# ═══════════════════════════════════════════════════════
# 二、模糊匹配与可解释排序
# ═══════════════════════════════════════════════════════
#: 排序层级，由高到低。
TIERS = ("prefix", "consecutive", "scattered")

#: 层级基数；相邻对加分最多 (len(q)-1)*10，越不过最小层级差 1000。
TIER_BASE = {"prefix": 3000, "consecutive": 2000, "scattered": 1000}

#: 层级 → i18n key（「全部」用于空查询）。
TIER_KEYS = {
    "all": "palette.rank.all",
    "prefix": "palette.rank.prefix",
    "consecutive": "palette.rank.consecutive",
    "scattered": "palette.rank.scattered",
}

START_PENALTY = 12
GAP_PENALTY = 8
ADJACENT_BONUS = 10

#: 匹配结果：``text/query`` 原文、``positions`` 命中的原串下标、
#: ``tier`` 排序依据、``score`` 可复算分数、``start`` 首个命中下标。
Match = namedtuple("Match", "text query positions tier score start")

#: 按键处理结果：``action`` ∈ move/query/execute/cancel/noop。
KeyResult = namedtuple("KeyResult", "action value")


def _ci_eq(a, b):
    """单字符大小写不敏感比较（逐字符，保证下标可直接用于原串）。"""
    return a == b or a.casefold() == b.casefold()


def _find(text, needle, start=0):
    """大小写不敏感的连续子串查找；返回起始下标，找不到返回 -1。"""
    n = len(needle)
    if n == 0:
        return start
    for i in range(start, len(text) - n + 1):
        if all(_ci_eq(text[i + j], needle[j]) for j in range(n)):
            return i
    return -1


def _score(tier, start, gaps, qlen):
    """固定公式：基数 - 起点×12 - 间隙×8 + 相邻对×10。"""
    return (TIER_BASE[tier] - int(start) * START_PENALTY
            - int(gaps) * GAP_PENALTY + max(0, int(qlen) - 1) * ADJACENT_BONUS)


def fuzzy_match(query, text):
    """子序列匹配；不命中返回 ``None``。

    三级判定顺序（先判前缀，再判整串连续，最后退化为贪心散落）保证判定
    与「排序依据」文案完全一致：只要文本以查询串开头就是前缀命中，不会
    因为贪心策略被误判成散落。
    """
    q, s = str(query or ""), str(text or "")
    if not q:
        return Match(s, q, (), "all", 0, 0)
    if not s or len(q) > len(s):
        return None
    start = _find(s, q)
    if start == 0:
        return Match(s, q, tuple(range(len(q))), "prefix",
                     _score("prefix", 0, 0, len(q)), 0)
    if start > 0:
        return Match(s, q, tuple(range(start, start + len(q))), "consecutive",
                     _score("consecutive", start, 0, len(q)), start)
    pos, j = [], 0
    for i, ch in enumerate(s):
        if j < len(q) and _ci_eq(ch, q[j]):
            pos.append(i)
            j += 1
    if j < len(q):
        return None
    positions = tuple(pos)
    gaps = (positions[-1] - positions[0] + 1) - len(positions)
    return Match(s, q, positions, "scattered",
                 _score("scattered", positions[0], gaps, len(q)), positions[0])


def reason_key(match):
    """匹配结果的排序依据 i18n key；``None`` 视为「全部」。"""
    tier = getattr(match, "tier", "all") if match is not None else "all"
    return TIER_KEYS.get(tier, "palette.rank.all")


def _item_text(item):
    """取条目的可匹配文本：``Command`` 用 title，字符串原样，其余读 title。"""
    if isinstance(item, str):
        return item
    if isinstance(item, Command):
        return item.title
    return str(getattr(item, "title", item))


def rank(query, items):
    """返回 ``[(item, Match)]``；空查询保持原始顺序，其余按可解释分数排序。

    决胜顺序：分数降序 → 起点升序 → 文本长度升序 → 原始下标升序。
    最后一项保证同一输入永远同一顺序（不依赖 sort 稳定性之外的随机因素）。
    """
    q = str(query or "")
    rows = []
    for index, item in enumerate(items):
        match = fuzzy_match(q, _item_text(item))
        if match is not None:
            rows.append((index, item, match))
    if q:
        rows.sort(key=lambda row: (-row[2].score, row[2].start,
                                   len(row[2].text), row[0]))
    return [(item, match) for _index, item, match in rows]


# ═══════════════════════════════════════════════════════
# 三、命令条目与键盘状态机
# ═══════════════════════════════════════════════════════
class Command(object):
    """一条命令。

    ``name`` 是稳定标识（命令名 / 路由 id），``title`` 是展示文本（可由调用方
    先本地化），``run`` 是执行体：可调用对象会在 Enter 时被调用；非可调用值
    原样作为执行结果返回；``None`` 时返回 ``name``。
    """

    __slots__ = ("name", "title", "run", "hint")

    def __init__(self, name, title=None, run=None, hint=None):
        self.name = str(name)
        self.title = str(title if title is not None else name)
        self.run = run
        self.hint = hint

    def __repr__(self):
        return "Command(%r, title=%r)" % (self.name, self.title)


#: 终端原始序列 / 别名 → 规范键名。全部键盘输入，不涉及鼠标事件。
KEY_ALIASES = {
    "\x1b[A": "up", "\x1bOA": "up", "arrow_up": "up", "ctrl+p": "up",
    "\x1b[B": "down", "\x1bOB": "down", "arrow_down": "down", "ctrl+n": "down",
    "\r": "enter", "\n": "enter", "return": "enter",
    "\x1b": "esc", "escape": "esc",
    "\x7f": "backspace", "\b": "backspace", "backspace": "backspace",
}


class PaletteState(object):
    """命令面板状态机：过滤、移动、执行、取消。

    纯状态，不写盘、不打印、不读终端；TUI 只需把按键喂给 :meth:`handle_key`，
    把 :func:`render` 的结果贴进帧即可。上下移动循环；输入任何字符都会重置
    光标到第一条（避免「过滤后仍指着旧下标」这类错位）。
    """

    def __init__(self, items, limit=8):
        self.items = list(items)
        self.limit = max(1, int(limit))
        self.query = ""
        self.index = 0
        self.offset = 0
        self.closed = False
        self.result = None
        self.matches = []
        self._refresh()

    def _refresh(self):
        self.matches = rank(self.query, self.items)
        self.index = 0
        self.offset = 0
        self._ensure_visible()

    def _ensure_visible(self):
        total = len(self.matches)
        if total <= 0:
            self.offset = 0
            return
        if self.index < self.offset:
            self.offset = self.index
        elif self.index >= self.offset + self.limit:
            self.offset = self.index - self.limit + 1
        self.offset = max(0, min(self.offset, max(0, total - self.limit)))

    @property
    def selected(self):
        """当前选中的 ``(item, Match)``；没有可选项时为 ``None``。"""
        if 0 <= self.index < len(self.matches):
            return self.matches[self.index]
        return None

    def visible(self):
        """当前窗口内的 ``[(item, Match)]``（供渲染，不含滚动条）。"""
        return self.matches[self.offset:self.offset + self.limit]

    def set_query(self, text):
        self.query = str(text or "")
        self._refresh()
        return self.query

    def move(self, delta):
        """上下移动；到顶/到底循环。返回新下标。"""
        if not self.matches:
            return self.index
        self.index = (self.index + int(delta)) % len(self.matches)
        self._ensure_visible()
        return self.index

    def execute(self):
        """执行当前项并结束面板；没有可选项返回 ``None`` 且不结束。"""
        hit = self.selected
        if hit is None:
            return None
        item = hit[0]
        self.closed = True
        run = getattr(item, "run", None)
        if callable(run):
            self.result = run()
        elif run is not None:
            self.result = run
        else:
            self.result = item.name if isinstance(item, Command) else item
        return self.result

    def cancel(self):
        """取消面板（不执行任何命令）。"""
        self.closed = True
        self.result = None
        return None

    def handle_key(self, key):
        """处理一次键盘输入，返回 :class:`KeyResult`。

        支持：↑/↓（含 Ctrl+P/N 与原始序列）、Enter、Esc、退格、任意可打印
        单字符。面板已结束（执行/取消过）时后续按键一律 ``noop``。
        """
        token = KEY_ALIASES.get(str(key), str(key))
        if self.closed:
            return KeyResult("noop", None)
        if token == "up":
            return KeyResult("move", self.move(-1))
        if token == "down":
            return KeyResult("move", self.move(1))
        if token == "enter":
            return KeyResult("execute", self.execute())
        if token == "esc":
            return KeyResult("cancel", self.cancel())
        if token == "backspace":
            if not self.query:
                return KeyResult("noop", None)
            return KeyResult("query", self.set_query(self.query[:-1]))
        if len(token) == 1 and token.isprintable():
            return KeyResult("query", self.set_query(self.query + token))
        return KeyResult("noop", None)


# ═══════════════════════════════════════════════════════
# 四、渲染（纯函数：状态 → 文本帧）
# ═══════════════════════════════════════════════════════
def highlight_spans(text, positions):
    """命中下标 → 连续区间 ``[(start, end)]``（``end`` 不含），供高亮分组。"""
    spans = []
    for i in sorted({int(p) for p in positions or ()}):
        if 0 <= i < len(text):
            if spans and spans[-1][1] == i:
                spans[-1] = (spans[-1][0], i + 1)
            else:
                spans.append((i, i + 1))
    return spans


def render_title(text, match, role="text", hit_role="accent"):
    """把标题按命中位置分段上色；未命中段用 ``role``，命中段用 ``hit_role``。

    两种状态（选中/未选中）调用本函数得到的前景 SGR 完全相同，选中只是
    之后叠背景，这是「选中只改前景以外的东西」的前提。
    """
    text = str(text)
    if match is None or not match.positions:
        return U.style(text, role)
    out = []
    last = 0
    for start, end in highlight_spans(text, match.positions):
        if start > last:
            out.append(U.style(text[last:start], role))
        out.append(U.style(text[start:end], hit_role, bold=True))
        last = end
    if last < len(text):
        out.append(U.style(text[last:], role))
    return "".join(out)


def _paint_row(text, match, selected):
    """一行结果：未选中直接返回；选中走 ``tui_roles.focus``（只叠背景）。"""
    row = " " + render_title(text, match)
    return R.focus(row) if selected else row


def render(state, t=None):
    """状态 → 文本帧（行列表，不含换行符）。

    帧结构：提示行 + 结果窗口 + 排序依据 + 快捷键说明；无匹配时插入
    空状态行。所有自然语言都经 ``t``（缺省 :func:`translate`）。
    """
    tr = t or translate
    lines = [U.style(tr("palette.prompt") + " ", "text.dim")
             + U.style(state.query, "text", bold=True)]
    if not state.matches:
        lines.append(U.style("  " + tr("palette.empty"), "text.dim"))
    for pos, (item, match) in enumerate(state.visible()):
        lines.append(_paint_row(_item_text(item), match,
                                state.offset + pos == state.index))
    hit = state.selected
    if hit is not None:
        match = hit[1]
        lines.append(U.style("  " + tr("palette.reason",
                                       reason=tr(reason_key(match)),
                                       score=match.score), "text.faint"))
    lines.append(U.style(tr("palette.hint"), "text.faint"))
    return lines


# ═══════════════════════════════════════════════════════
# 五、选中态断言：只许改背景
# ═══════════════════════════════════════════════════════
_SGR_RE = re.compile(r"\x1b\[([0-9;]*)m")
_ATTR_ON = {1: "bold", 2: "dim", 3: "italic", 4: "underline", 9: "strike"}


def _ext_color(parts, j):
    """解析 ``38/48`` 扩展颜色，返回 ``(值, 新下标)``；非法返回 ``(None, j)``。"""
    if j + 1 >= len(parts):
        return None, j
    mode = parts[j + 1]
    if mode == "5" and j + 2 < len(parts):
        return ("256", int(parts[j + 2])), j + 2
    if mode == "2" and j + 4 < len(parts):
        return ("rgb", tuple(int(x) for x in parts[j + 2:j + 5])), j + 4
    return None, j


def _scan_cells(line):
    """ANSI 行 → 逐显示字符的 ``(ch, fg, bg, attrs)``，断言用最小解析器。"""
    cells = []
    fg = bg = None
    attrs = frozenset()
    i, n = 0, len(line)
    while i < n:
        m = _SGR_RE.match(line, i)
        if not m:
            cells.append((line[i], fg, bg, attrs))
            i += 1
            continue
        parts = [p for p in m.group(1).split(";") if p != ""] or ["0"]
        j = 0
        while j < len(parts):
            p = parts[j]
            if p in ("0", "00"):
                fg = bg = None
                attrs = frozenset()
            elif p == "39":
                fg = None
            elif p == "49":
                bg = None
            elif p in ("38", "48"):
                got, j = _ext_color(parts, j)
                if got is not None:
                    if p == "38":
                        fg = got
                    else:
                        bg = got
            elif p.isdigit():
                v = int(p)
                if 30 <= v <= 37:
                    fg = ("16", v - 30)
                elif 90 <= v <= 97:
                    fg = ("16", v - 90 + 8)
                elif 40 <= v <= 47:
                    bg = ("16", v - 40)
                elif 100 <= v <= 107:
                    bg = ("16", v - 100 + 8)
                elif v in _ATTR_ON:
                    attrs = attrs | {_ATTR_ON[v]}
            j += 1
        i = m.end()
    return cells


def check_selection_invariant(plain, selected):
    """断言「选中只改背景」：返回问题列表，空列表 = 合规。

    判据：逐 cell 字符相同、前景相同、属性相同，且至少一处背景发生变化。
    """
    a, b = _scan_cells(str(plain)), _scan_cells(str(selected))
    problems = []
    if len(a) != len(b):
        problems.append("cell 数不同：%d -> %d" % (len(a), len(b)))
    bg_changed = False
    for idx, (ca, cb) in enumerate(zip(a, b)):
        if ca[0] != cb[0]:
            problems.append("cell#%d 字符 %r -> %r" % (idx, ca[0], cb[0]))
        if ca[1] != cb[1]:
            problems.append("cell#%d 前景 %r -> %r" % (idx, ca[1], cb[1]))
        if ca[3] != cb[3]:
            problems.append("cell#%d 属性 %r -> %r"
                            % (idx, sorted(ca[3]), sorted(cb[3])))
        if ca[2] != cb[2]:
            bg_changed = True
    if not bg_changed:
        problems.append("选中后底色没有任何变化")
    return problems
