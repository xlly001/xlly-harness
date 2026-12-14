# -*- coding: utf-8 -*-
"""统一 diff（unified diff）应用到文本：**文本进、文本出**，绝不落盘。

为什么单独成模块
----------------
`tools/apply_patch.py` 已经把「补丁 -> 文件」这条链路做完了，但它绑定在
路径安全、事务落盘、目录创建上；并行开发期任何人都不该为了「把补丁应用到
一段字符串」去碰别人的文件。本模块只做纯函数变换：输入 `(text, diff)`，
输出 `ApplyResult`；要不要写盘、写到哪里，由调用方决定。

钉死的语义（违反任意一条都算实现错误）
--------------------------------------
1. **绝不模糊匹配**。上下文行逐字比对；不符即整条拒绝，返回
   `context_mismatch`，并给出「第几个 hunk、第几行、期望什么、实际什么」。
   不存在「跳过这个 hunk 继续应用后面的」——半个补丁比没有补丁更危险。
2. **原子性**。任一 hunk 失败，`ApplyResult.text` 就是调用方传进来的那个
   字符串对象本身（不是副本），逐字节不变。内部只在列表副本上推进。
3. **hunk 偏移显式**。允许 hunk 头行号与真实位置不符（前面的 hunk 改变过
   行数），但落点只能由「上下文在全文唯一命中」确定；同一上下文出现多次
   一律报 `ambiguous_context`，绝不取第一个。
   旧侧为空（纯插入）时没有可比对的上下文，只能信 hunk 头行号，这是唯一
   例外，且按**源文本是否为空**分区：
     · 源文本非空：头行号按「插入到第 N 行之前」解释，必须落在 `1..len+1`；
       `0` 或 `>len+1` 都报 `context_mismatch` /
       `reason=insert_offset_out_of_range`，既不夹到末行、也不追加到末尾。
     · 源文本为空：`0` 与 `1` 等价，都表示「插到第 1 行」，即「把一段内容
       补进空文本」。git 给**新建文件**生成的标准形式就是 `@@ -0,0 +1,N @@`，
       所以空文本必须放行这一形式。
   为什么非空时反而要拒 `0`：git 只在新建文件时写 `-0,0`。对着**已有内容**
   写 `-0,0`，说明生成补丁的一方与接收的一方对文件状态的认知已经不一致了
   （一方以为文件不存在），这正是应当拒绝而非猜测的时刻。
   负行号在统一 diff 语法里不可表示（`-(\\d+)` 不匹配），会在解析阶段成为
   `bad_patch`。
4. **原行尾逐行保留，混排绝不被静默归一**。每一行单独记着自己的行尾
   （`\\r\\n` / `\\n` / 文末无），重建时按行拼回：**没被 hunk 覆盖的行，
   一个字节都不动**。被替换的行沿用被替换位置的原有风格；纯插入沿用插入点
   的风格；只有补丁新侧显式写了 `\\ No newline at end of file`，才把末行
   换成「无换行」。
   为什么不整体归一：CRLF 与 LF 混排是常态（粘贴几行、某编辑器补一段）。
   一旦全篇被重写成一种行尾，调用方写回仓库后 diff 里会多出几百行「什么
   都没改」的变化——工具并没有算错补丁，却让人以为它改坏了文件。这种
   「结果对、观感像事故」的失败比直接报错更难查，所以本模块不做归一，
   也不提供归一开关：需要统一行尾是调用方的格式化决策，不是补丁器的权力。
5. **末行无换行单独处理**。`\\ No newline at end of file` 只允许挂在旧侧或
   新侧的**最后一行**；挂得上就按它决定结果末尾有没有换行，绝不悄悄补一个。
   新侧标记若落在文本中间（hunk 没顶到文件尾）同样拒绝：那等于把两行粘成
   一行，是破坏性结果。
6. **解析错误与语义错误分开**。语法问题（无 `@@` 头、计数不符、行首非法、
   多文件）一律 `bad_patch`；语法正确但落不下去才是 `context_mismatch` /
   `ambiguous_context`。三者是不同 `code`，调用方可以分别处理。
7. **不写文件**。本模块不 import `os` / `io`，不调 `open`，不做任何 I/O。

行号口径（钉死）
----------------
`hunk_index` 从 **1** 起，指补丁里的第几个 hunk。
`line_no` 是 **1 基**，基准是**该 hunk 应用之前**的文本——即「前面的 hunk
已应用、失败这个 hunk 尚未应用」的那一刻。它既不是调用方原始输入的绝对
行号，也不是该 hunk 应用之后的行号。拿它去对照时，应先应用掉前面的 hunk
再数行。`expected` / `actual` 是那一行的内容（不含换行符）；`actual_present`
为 `False` 表示那一行在实际文本里根本不存在（越界），不是「空行」。
`reason=insert_offset_out_of_range` 时，`line_no` 就是补丁头里那个越界的 N。

`code` 与 `reason` 的分工
-------------------------
`code` 是**处置类别**，只有三个：`bad_patch`（补丁自身坏）、
`context_mismatch`（补丁不适配这段文本）、`ambiguous_context`（不适配，
且原因是落点不唯一）。`reason` 是**机器可读细因**（`count_mismatch` /
`multi_file` / `insert_offset_out_of_range` …）。同一处置不新增顶层码，
否则调用方要为同一个分支写两遍。

多文件补丁
----------
本模块只针对**单个文本**。检测到第二组 `---` / `+++` 时直接 `bad_patch`
（reason=`multi_file`），不猜「第一个文件是不是我要的那份」。

国际化
------
本模块不取词、不 `print`。用户可见文案由调用方按 `I18N_KEYS[code]` 取。
`GLOSSARY` 是随本模块交付的 10 语种词条块（占位符跨语种一致），待合并进
`xlly_harness/i18n_data/`；合并前它只是数据，不参与任何运行时取词。

零第三方依赖；无 `os.name` / `sys.platform` / `platform.system` 分支。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

__all__ = [
    "ApplyResult",
    "CODE_AMBIGUOUS_CONTEXT",
    "CODE_BAD_PATCH",
    "CODE_CONTEXT_MISMATCH",
    "GLOSSARY",
    "I18N_KEYS",
    "LANGS",
    "apply_unified_diff",
]

#: 补丁语法错误（没有 `@@` 头、计数不符、行首非法、多文件……）。
CODE_BAD_PATCH = "bad_patch"
#: 语法正确，但上下文在实际文本里对不上。
CODE_CONTEXT_MISMATCH = "context_mismatch"
#: 语法正确，但同一上下文在文本里出现多次，拒绝猜。
CODE_AMBIGUOUS_CONTEXT = "ambiguous_context"

#: `code -> i18n key`。调用方按 code 取词，不读本模块的任何自然语言。
I18N_KEYS = {
    CODE_BAD_PATCH: "patch_applier.bad_patch",
    CODE_CONTEXT_MISMATCH: "patch_applier.context_mismatch",
    CODE_AMBIGUOUS_CONTEXT: "patch_applier.ambiguous_context",
}

#: 预设语种（与 `xlly_harness.i18n.LANGS` 同集合；此处不 import 以免拉起取词层）。
LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

#: 10 语种词条块。占位符集合跨语种必须一致：
#: `bad_patch` -> {reason}；`context_mismatch` -> {hunk}{line}{expected}{actual}；
#: `ambiguous_context` -> {hunk}{count}。数字口径见测试 `t10_i18n`。
GLOSSARY = {
    "patch_applier.bad_patch": {
        "zh": "补丁语法错误：{reason}",
        "en": "Invalid patch syntax: {reason}",
        "ja": "パッチの構文エラー：{reason}",
        "ko": "패치 구문 오류: {reason}",
        "es": "Error de sintaxis del parche: {reason}",
        "fr": "Erreur de syntaxe du correctif : {reason}",
        "de": "Fehler in der Patch-Syntax: {reason}",
        "ru": "Ошибка синтаксиса патча: {reason}",
        "pt": "Erro de sintaxe do patch: {reason}",
        "zh-TW": "補丁語法錯誤：{reason}",
    },
    "patch_applier.context_mismatch": {
        "zh": "第 {hunk} 个补丁块上下文不匹配：第 {line} 行期望「{expected}」，实际「{actual}」",
        "en": "Hunk {hunk} context mismatch: line {line} expected \"{expected}\", found \"{actual}\"",
        "ja": "ハンク {hunk} のコンテキスト不一致：{line} 行目は「{expected}」を期待しましたが「{actual}」でした",
        "ko": "헝크 {hunk} 컨텍스트 불일치: {line}번째 줄에 \"{expected}\"가 필요하지만 \"{actual}\"입니다",
        "es": "El contexto del bloque {hunk} no coincide: se esperaba \"{expected}\" en la línea {line} y se encontró \"{actual}\"",
        "fr": "Contexte du bloc {hunk} incompatible : ligne {line}, attendu « {expected} », trouvé « {actual} »",
        "de": "Kontext von Hunk {hunk} passt nicht: Zeile {line} erwartet \"{expected}\", gefunden \"{actual}\"",
        "ru": "Контекст блока {hunk} не совпадает: в строке {line} ожидалось \"{expected}\", получено \"{actual}\"",
        "pt": "Contexto do bloco {hunk} não corresponde: linha {line} esperava \"{expected}\", obteve \"{actual}\"",
        "zh-TW": "第 {hunk} 個補丁區塊上下文不符：第 {line} 行期望「{expected}」，實際「{actual}」",
    },
    "patch_applier.ambiguous_context": {
        "zh": "第 {hunk} 个补丁块的上下文在文中出现 {count} 次，拒绝猜测落点",
        "en": "Hunk {hunk} context occurs {count} times; refusing to guess the target",
        "ja": "ハンク {hunk} のコンテキストが {count} 箇所に一致するため、適用位置を推測しません",
        "ko": "헝크 {hunk}의 컨텍스트가 {count}곳에서 일치하므로 적용 위치를 추측하지 않습니다",
        "es": "El contexto del bloque {hunk} aparece {count} veces; no se adivina la ubicación",
        "fr": "Le contexte du bloc {hunk} apparaît {count} fois ; aucune supposition sur l'emplacement",
        "de": "Der Kontext von Hunk {hunk} kommt {count}-mal vor; die Zielstelle wird nicht geraten",
        "ru": "Контекст блока {hunk} встречается {count} раз; позиция не угадывается",
        "pt": "O contexto do bloco {hunk} aparece {count} vezes; a posição não é adivinhada",
        "zh-TW": "第 {hunk} 個補丁區塊的上下文在文中出現 {count} 次，拒絕猜測落點",
    },
}

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_CRLF = "\r\n"
_LF = "\n"


@dataclass(frozen=True)
class ApplyResult:
    """应用结果。`ok=True` 时只看 `text`；`ok=False` 时 `text` 原样返回。

    失败字段口径：
      * `code`      —— `bad_patch` / `context_mismatch` / `ambiguous_context`；
      * `reason`    —— 机器可读细因（如 `count_mismatch` / `multi_file`）；
      * `hunk_index`—— 1 基，第几个 hunk；语法错误时可能为 0；
      * `line_no`   —— 当前文档的 1 基行号（越界时也如实给出期望行号）；
      * `expected` / `actual` —— 该行期望内容与实际内容（不含换行符）；
      * `actual_present` —— 实际文本里那一行是否存在（`False`=越界）；
      * `matches` / `positions` —— 歧义命中数与 1 基候选行号元组。
    """

    ok: bool
    text: str
    code: str = ""
    reason: str = ""
    hunk_index: int = 0
    line_no: int = 0
    expected: str = ""
    actual: str = ""
    actual_present: bool = True
    matches: int = 0
    positions: tuple = ()
    hunks: int = 0
    added: int = 0
    removed: int = 0


class _BadPatch(Exception):
    """补丁语法错误（内部用，不外抛）。"""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = str(reason)


class _ApplyFailure(Exception):
    """补丁语法对、但落不下去（内部用，不外抛）。"""

    def __init__(self, code, reason, hunk_index=0, line_no=0, expected="",
                 actual="", actual_present=True, matches=0, positions=()):
        super().__init__(reason)
        self.code = str(code)
        self.reason = str(reason)
        self.hunk_index = int(hunk_index)
        self.line_no = int(line_no)
        self.expected = str(expected)
        self.actual = str(actual)
        self.actual_present = bool(actual_present)
        self.matches = int(matches)
        self.positions = tuple(positions)


class _PatchLine:
    """一行补丁体：`tag` 是 `' '` / `'-'` / `'+'`，`text` 是去掉前缀后的内容。"""

    __slots__ = ("tag", "text", "no_eol")

    def __init__(self, tag, text):
        self.tag = tag
        self.text = text
        self.no_eol = False


@dataclass(frozen=True)
class _Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    body: tuple
    old_no_eol: object = None
    new_no_eol: object = None

    def old_lines(self):
        """旧侧序列（上下文 + 删除行）。"""
        return [p.text for p in self.body if p.tag != "+"]

    def new_lines(self):
        """新侧序列（上下文 + 新增行）。"""
        return [p.text for p in self.body if p.tag != "-"]

    @property
    def added(self):
        return sum(1 for p in self.body if p.tag == "+")

    @property
    def removed(self):
        return sum(1 for p in self.body if p.tag == "-")


# ── 公共入口 ──────────────────────────────────────────────────
def apply_unified_diff(text, diff):
    """把 `diff` 应用到 `text`，返回 `ApplyResult`；预期错误一律不抛异常。

    成功：`ok=True`，`text` 是新文本，`hunks` / `added` / `removed` 给统计。
    失败：`ok=False`，`text` 就是传入的 `text` 对象本身（逐字节不变），
    `code` / `hunk_index` / `line_no` / `expected` / `actual` 给出定位。
    """
    original = text if isinstance(text, str) else str(text)
    patch_text = diff if isinstance(diff, str) else str(diff)

    try:
        hunks = _parse_patch(patch_text)
    except _BadPatch as exc:
        return ApplyResult(ok=False, text=original, code=CODE_BAD_PATCH,
                           reason=exc.reason)

    lines = _split_text(original)
    current = lines
    added = 0
    removed = 0
    for index, hunk in enumerate(hunks, 1):
        added += hunk.added
        removed += hunk.removed
        try:
            current = _apply_hunk(current, hunk, index)
        except _ApplyFailure as exc:
            return ApplyResult(
                ok=False, text=original, code=exc.code, reason=exc.reason,
                hunk_index=exc.hunk_index, line_no=exc.line_no,
                expected=exc.expected, actual=exc.actual,
                actual_present=exc.actual_present, matches=exc.matches,
                positions=exc.positions)

    return ApplyResult(ok=True, text=_join_text(current),
                       hunks=len(hunks), added=added, removed=removed)


# ── 文本拆分 / 重建（逐行记行尾，绝不归一） ────────────────────
class _Line:
    """一行正文：`text` 不含行尾，`eol` 是它自己的行尾（`""` = 文末无换行）。"""

    __slots__ = ("text", "eol")

    def __init__(self, text, eol):
        self.text = text
        self.eol = eol


def _split_text(text):
    """`text -> [_Line...]`：逐行切分，**每行记住自己的行尾**，不做归一。

    只认 `\\r\\n` 与 `\\n`；孤立一个 `\\r` 不当作换行（留在正文里）。混排
    文本因此可以原样切回：CRLF 行带 `\\r\\n`，LF 行带 `\\n`，末行无换行
    带空串。`_join_text` 直接拼接，所以未被 hunk 覆盖的行逐字节不变。
    """
    lines = []
    start = 0
    total = len(text)
    while start < total:
        pos = text.find("\n", start)
        if pos < 0:
            lines.append(_Line(text[start:], ""))
            break
        if pos > start and text[pos - 1] == "\r":
            lines.append(_Line(text[start:pos - 1], _CRLF))
        else:
            lines.append(_Line(text[start:pos], _LF))
        start = pos + 1
    return lines


def _join_text(lines):
    """`[_Line...] -> text`：按行拼回 `text + eol`，不重新发明行尾。"""
    return "".join(line.text + line.eol for line in lines)


def _contents(lines):
    """取正文列表（不含行尾），供逐字比对。"""
    return [line.text for line in lines]


def _default_eol(lines):
    """给新增行挑行尾：取文中第一个有行尾的行的风格；全文无行尾时用 `\\n`。"""
    for line in lines:
        if line.eol:
            return line.eol
    return _LF


# ── 解析 ──────────────────────────────────────────────────────
def _split_patch_lines(diff):
    """按 `\\n` 切补丁，去掉末尾换行造成的空尾项，并剔除每行的 `\\r`。"""
    raw = diff.split("\n")
    if raw and raw[-1] == "":
        raw.pop()
    return [line[:-1] if line.endswith("\r") else line for line in raw]


def _parse_patch(diff):
    """`diff -> [_Hunk...]`；语法问题抛 `_BadPatch`，不猜。"""
    rows = _split_patch_lines(diff)
    if not rows:
        raise _BadPatch("empty_patch")

    hunks = []
    seen_hunk = False
    index = 0
    total = len(rows)
    while index < total:
        row = rows[index]
        match = _HUNK_RE.match(row)
        if match is not None:
            seen_hunk = True
            hunk, index = _parse_hunk(rows, index, match)
            hunks.append(hunk)
            continue
        if row.startswith("--- ") or row.startswith("+++ "):
            if seen_hunk:
                raise _BadPatch("multi_file")   # 单文本模块，不猜是哪一份
            index += 1
            continue
        if row == "":
            index += 1
            continue
        if not seen_hunk:
            index += 1                          # git 文件头（diff --git/index/…）
            continue
        raise _BadPatch("trailing_garbage")

    if not hunks:
        raise _BadPatch("no_hunk_header")
    return hunks


def _parse_hunk(rows, start, match):
    """解析一个 hunk，返回 `(_Hunk, 下一行下标)`。"""
    old_start = int(match.group(1))
    old_count = int(match.group(2)) if match.group(2) is not None else 1
    new_start = int(match.group(3))
    new_count = int(match.group(4)) if match.group(4) is not None else 1

    body = []
    old_seen = 0
    new_seen = 0
    index = start + 1
    total = len(rows)
    while index < total:
        row = rows[index]
        if row.startswith("\\"):
            if not body:
                raise _BadPatch("dangling_no_newline")
            if body[-1].no_eol:
                raise _BadPatch("duplicate_no_newline")
            body[-1].no_eol = True
            index += 1
            continue
        if row.startswith("@@"):
            break                               # 下一个 hunk 开始
        if old_seen == old_count and new_seen == new_count:
            # 计数已满足：hunk 体到此为止。`---`/`+++` 是下一份文件（本模块
            # 只吃单文本），空行是邮件补丁的分隔，其余行交给外层判「体后垃圾」。
            if row.startswith("--- ") or row.startswith("+++ ") or row == "":
                break
            if row[0] in (" ", "-", "+"):
                raise _BadPatch("count_mismatch")   # 头里少写了行数
            break
        if row == "":
            raise _BadPatch("blank_line_in_hunk")
        tag = row[0]
        if tag not in (" ", "-", "+"):
            raise _BadPatch("bad_line_prefix")
        if tag != "+":
            old_seen += 1
        if tag != "-":
            new_seen += 1
        if old_seen > old_count or new_seen > new_count:
            raise _BadPatch("count_mismatch")
        body.append(_PatchLine(tag, row[1:]))
        index += 1

    if old_seen != old_count or new_seen != new_count:
        raise _BadPatch("count_mismatch")
    if not body:
        raise _BadPatch("empty_hunk")

    old_no_eol = None
    new_no_eol = None
    old_pos = 0
    new_pos = 0
    for item in body:
        if item.tag != "+":
            if item.no_eol:
                old_no_eol = old_pos
            old_pos += 1
        if item.tag != "-":
            if item.no_eol:
                new_no_eol = new_pos
            new_pos += 1
    # 「无末行换行」只可能在文件末尾，所以只允许挂在两侧各自最后一行。
    if old_no_eol is not None and old_no_eol != old_count - 1:
        raise _BadPatch("no_newline_not_last")
    if new_no_eol is not None and new_no_eol != new_count - 1:
        raise _BadPatch("no_newline_not_last")

    hunk = _Hunk(old_start=old_start, old_count=old_count, new_start=new_start,
                 new_count=new_count, body=tuple(body),
                 old_no_eol=old_no_eol, new_no_eol=new_no_eol)
    return hunk, index


# ── 应用 ──────────────────────────────────────────────────────
def _find_all(haystack, needle):
    """`needle` 在 `haystack` 里所有 0 基起点（逐字相等，不做模糊匹配）。"""
    size = len(needle)
    if size == 0:
        return []
    first = needle[0]
    limit = len(haystack) - size
    hits = []
    for pos in range(limit + 1):
        if haystack[pos] == first and haystack[pos:pos + size] == needle:
            hits.append(pos)
    return hits


def _divergence(lines, old_seq, old_start):
    """零命中时定位第一处不符：`(line_no, expected, actual, actual_present)`。"""
    base = max(old_start - 1, 0)
    for offset, want in enumerate(old_seq):
        pos = base + offset
        if pos >= len(lines):
            return pos + 1, want, "", False
        if lines[pos] != want:
            return pos + 1, want, lines[pos], True
    return base + 1, old_seq[0], "", False


def _apply_hunk(lines, hunk, index):
    """应用单个 hunk，返回新行列表；落不下去抛 `_ApplyFailure`。

    未被覆盖的行**原样搬走**（连行尾字节）；只有被替换/新增的行由补丁决定
    正文，其行尾沿用「被替换位置原有的风格」，纯插入沿用插入点的风格。
    唯一例外：新侧显式 `\\ No newline at end of file` 且顶到文件尾时，末行
    行尾置空。
    """
    old_seq = hunk.old_lines()
    new_seq = hunk.new_lines()

    if not old_seq:
        # 纯插入：没有可比对的上下文，只能信头行号（「插到第 N 行之前」）。
        # 空文本是唯一放行 `-0,0` 的场合（git 新建文件的标准形式）；非空文本
        # 写 0 说明两边对文件状态认知不一致，拒绝。越界不夹到末行、不追加。
        if hunk.old_start == 0 and not lines:
            anchor = 0
        elif 1 <= hunk.old_start <= len(lines) + 1:
            anchor = hunk.old_start - 1
        else:
            raise _ApplyFailure(CODE_CONTEXT_MISMATCH,
                                "insert_offset_out_of_range", index,
                                hunk.old_start, "", "", False)
    else:
        contents = _contents(lines)
        hits = _find_all(contents, old_seq)
        if not hits:
            line_no, expected, actual, present = _divergence(
                contents, old_seq, hunk.old_start)
            raise _ApplyFailure(CODE_CONTEXT_MISMATCH, "context", index,
                                line_no, expected, actual, present)
        if len(hits) > 1:
            raise _ApplyFailure(CODE_AMBIGUOUS_CONTEXT, "multiple_matches",
                                index, hits[0] + 1, old_seq[0],
                                contents[hits[0]], True, len(hits),
                                tuple(hit + 1 for hit in hits))
        anchor = hits[0]

    old_slice = lines[anchor:anchor + len(old_seq)]
    at_eof = anchor + len(old_seq) == len(lines)

    if hunk.old_no_eol is not None and not (at_eof and old_slice[-1].eol == ""):
        raise _ApplyFailure(CODE_CONTEXT_MISMATCH, "eof_newline_mismatch",
                            index, len(lines), old_seq[-1], old_seq[-1],
                            at_eof and bool(lines))
    if hunk.new_no_eol is not None and not at_eof:
        # 新侧说「此后无换行」，hunk 却没顶到文件尾：会把两行粘成一行。
        raise _ApplyFailure(CODE_CONTEXT_MISMATCH, "eof_newline_mismatch",
                            index, anchor + len(new_seq), new_seq[-1], "", False)

    fallback = _default_eol(lines)
    built = []
    for offset, body in enumerate(new_seq):
        eol = fallback
        if offset < len(old_slice) and old_slice[offset].eol:
            eol = old_slice[offset].eol          # 1:1 替换：沿用该行原风格
        elif old_slice and old_slice[-1].eol:
            eol = old_slice[-1].eol              # 多出来的新增行：跟块尾风格
        built.append(_Line(body, eol))

    if hunk.new_no_eol is not None and built:
        built[-1].eol = ""
    return lines[:anchor] + built + lines[anchor + len(old_seq):]
