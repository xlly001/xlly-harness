# -*- coding: utf-8 -*-
"""选项名 / 工具名 / 命令名的「你是不是想用 X」建议（纯函数，无 IO、不联网、不打印）。

定位
----
``suggest(query, candidates, limit=3)`` 只回答一件事：**在这组候选名里，哪些与用户
输入足够像，值得提示**。它不渲染文案、不写日志、不碰磁盘；返回的是结构化数据，
``original`` 始终是候选集里的原始字符串，界面层自己决定怎么显示、是否显示。

本模块的底线是**宁可不出建议，也不要出离谱建议**：宁可返回空列表让调用方保持
沉默，也不把「最接近的那个」硬塞给用户。错误的名字比没有名字更难纠正。

两把尺子，不能混用
------------------
1. **拉丁字母 / 西里尔字母走编辑距离**。逐字符比较符合这两种文字的书写直觉。
   真正参与匹配的是 ``cost``：先对两侧做归一化（大小写、分隔符），再算编辑距离，
   并在较短一侧是较长一侧完整词根时减 1（前缀 / 后缀奖励）。例如 ``tools`` 与
   ``get_tools`` 的原始编辑距离是 4，归一化（去掉下划线）后是 3，奖励 1 后
   ``cost=2``，因此能命中 ``get_tools``。奖励仅在较短一侧长度 >= 4 时生效，
   避免 ``cat`` 借奖励去命中 ``catalog``。
2. **CJK 走二元组重合度**。中文按字符编辑距离几乎无意义：``工具`` 与 ``工作``
   编辑距离是 1，却毫无关系；而 ``工具`` 与 ``工具条`` 共享二元组 ``工具``，才是
   有意义的相近。CJK 的 ``cost`` 是把二元组对称差除以 2 上取整得到的近似字符差。

**两把尺子都只产出 ``cost``，阈值只认 ``cost``。** ``distance`` 是另一回事：它
永远是**原始查询串与原始候选串之间的真 Levenshtein**，不做大小写 / 分隔符归一、
不做前后缀奖励、不参与命中判定，也不参与排序。``distance == 0`` 当且仅当两串
完全相同。

CJK 相似度为什么不能直接用 Dice
-------------------------------
Dice 的分母是两侧二元组总数之和。短候选的分母天然更小：``工具条`` 与 ``工具``
只共享一个二元组，Dice 却是 ``2/(2+1)=0.667``；同长、只差一个字的 ``工具栏``
只有 ``2/(2+2)=0.5``。直接按 Dice 排序会得到「越短越像」，任何三字查询都会
优先撞上它的两字前缀，而用户打错一个字时最想要的通常是同长度候选。
因此排序 / 阈值使用的 ``cjk_similarity`` 是
``Dice * min(字符数) / max(字符数)``：长度差被显式惩罚，同长候选不再吃亏；
但它不是「长度优先」——短候选若重合度显著更高，仍可凭分数胜出（测试用
``命令行工具条码`` 的两条候选对照钉住这一点）。

长度比的算术后果：不可达区间
----------------------------
设查询 ``m`` 字、候选 ``n`` 字且 ``n <= m``（否则交换两者）。Dice 的上限出现在
候选整体被查询包含时：共同二元组 ``n-1``，两侧二元组分别为 ``m-1`` 与
``n-1``，于是

    Dice_max  = 2(n-1) / ((m-1) + (n-1))
    score_max = Dice_max * n/m = 2n(n-1) / (m(m+n-2))

要求 ``score_max >= τ``，整理成 ``n`` 的二次式：

    2n^2 - (2 + τm)n + τm(2 - m) >= 0

取正根并上取整（且受 ``n <= m`` 约束）：

    n >= ceil( ((2 + τm) + sqrt((2+τm)^2 + 8τm(m-2))) / 4 )

代入实测阈值 ``τ = 0.5``（``CJK_MIN_SCORE`` / ``CJK_SHORT_SCORE``）：

    m = 4   -> n >= 3    （2 字候选上限 4/16 = 0.25，永远不达标）
    m = 3   -> n >= 3    （2 字候选上限 4/9 ≈ 0.444，永远不达标）
    m 很大  -> n/m 的下界趋于 (1 + sqrt(17)) / 8 ≈ 0.6404

这不是「结果恰好不满意」，而是**结构性不可达**：候选再像，只要长度比落在
区间外，分数上限就低于阈值。``工具条`` 查询下的 ``工具``（3 字 vs 2 字）得
``4/9``，被整体排除，连「排第二」都不会出现。该结论由
``test_short_candidate_is_structurally_unreachable`` 钉住——这条测试若红，
说明长度比口径被改了，需要重新决定是否接受这个后果，不能当成 bug 修回去。

阈值按长度自适应（写死的规则）
------------------------------
``max_edit_distance(length)`` 的取值表：

    length <= 3   -> 1
    length <= 6   -> 2
    length <= 12  -> 3
    length > 12   -> 4

**短词最多允许 1 处差异**，因为 3 个字符的词只要允许 2 处差异，就只剩 1 个字符
相同，``cat`` 会开始命中 ``dog`` 之外的几乎任何三字词；允许 1 处时，``cat`` 只
命中 ``car`` / ``cut`` / ``cats`` 这类真实笔误。长词信息量大，多一处差异仍然
大概率同源，因此逐档放宽。阈值取**较短一侧**的长度，防止长候选借长度优势把
短查询吸过去。

阈值比较**只看 ``cost``**：``cost <= max_edit_distance(较短一侧长度)``。
``distance`` 即使大于该阈值也不影响命中（例如 ``tools`` -> ``get_tools``：
``distance=4``、``cost=2``，阈值 2，命中由 ``cost`` 决定）。这样阈值表只有
一套口径，不会出现「一处用真距离、另一处用加权值」的漂移。

CJK 的 ``cost`` 同样套用这张长度表；短词（``<= 3``）的相似度下限取 0.5：
3 字词改 1 字后只剩 1 个共同二元组，惩罚前 Dice 正好 0.5，若下限高于 0.5，
「最多 1 处差异」就无法成立；毫无共同二元组的词分数为 0，仍会被拒绝，不会
因此放进无关词。

返回结构与 ``reason``
---------------------
``suggest`` 返回 ``SuggestResult``（``list`` 的子类，元素为 ``Suggestion``）：

    reason == "no_candidate"      调用方一个候选都没给（``None`` / ``[]`` / 全是
                                  非字符串），没有可比较的对象；
    reason == "below_threshold"   候选给了，但都达不到阈值；
    reason == "no_query"          查询本身是空串 / 纯分隔符 / 无法转为字符串；
    reason == ""                  有命中。

候选集为空时**返回空列表**（``result == []`` 为真），同时保留 ``reason``，调用方
据此区分「你没给候选」与「给了但都不像」。空查询单独用 ``no_query``，不伪装成
上述两种之一，否则「给了候选、只是查询为空」会被误报成「没给候选」。

每条建议带五个字段：``original`` 是候选原字符串；``distance`` 是原始串之间的
真 Levenshtein（只做展示，不参与任何判定）；``cost`` 是阈值与排序实际使用的
代价；``score`` 是归一化相似度（0~1）；``kind`` 标明用的是哪把尺子。

两把尺子的 ``score`` 不是同一个量纲
-----------------------------------
``_match_edit`` 与 ``_match_cjk`` 的命中会进入同一个列表，但它们的 ``score``
不是同一把尺子：

    编辑尺：score = 1 - cost / 归一化后最长字符数
            （cost 是字符编辑次数，按长度线性摊薄）
    CJK 尺：score = Dice * min/max
            （cost 是二元组对称差折半，score 是重合率乘长度比）

两者都落在 ``[0, 1]``、都随各自 ``cost`` 单调不增、接受下限都是 0.5，但同一个
数值不代表同样的相似程度：2 字词改 1 字得 0.5，3 字词改 1 字得 0.667，而 CJK
三字词改 1 字是 0.5。跨尺子按数值大小排序不会报错，只会在混排输入下给出反直觉
顺序，因此**不这么做**。

排序键是 ``(kind_rank, -score, original)``：``kind_rank`` 对 CJK 尺取 0、对
编辑尺取 1，本命尺子的命中排在跨文字系统的退化匹配之前；``score`` 只在同一把
尺子内部比较。非 CJK 查询下所有命中都走编辑尺，``kind_rank`` 恒为 1，排序
结果与只按 ``(-score, original)`` 排序完全一致。跨尺同现的实测见
``test_cross_kind_scores_are_not_same_ruler``。

稳定性
------
同分候选按 ``original`` 字典序升序输出；排序键只有
``(kind_rank, -score, original)``，不依赖 ``set`` / ``dict`` 的迭代顺序，也不
依赖候选输入顺序。同一组输入在任意 ``PYTHONHASHSEED`` 下输出一致（测试用两个
种子实跑比对）。

若多个候选的归一化名相同（例如 ``Get-Tools`` 与 ``get_tools``），只保留
``original`` 字典序最小的那个写法作为代表元。这样既不会给出看起来重复的建议，
也保证「换一个候选顺序」不会换出一个不同的原始写法。

归一化只用于比较，不回显
------------------------
``Get-Tools`` / ``get tools`` / ``get_tools`` 归一后都是 ``gettools``，视为同一个
名字；但返回的 ``original`` 永远是候选集里的原字符串，绝不回显归一化结果。
归一化只做两件事：``casefold`` + 去掉分隔符（空白、连字符、下划线、斜杠、
反斜杠、点号、冒号）。它不改变调用方传入的任何对象。

绝不改输入
----------
查询、候选列表、候选字符串都不会被原地修改。``Suggestion`` 是冻结数据类，
``SuggestResult`` 是新列表；测试对候选列表做深拷贝前后比对。

截断不静默
----------
默认最多返回 3 条（``DEFAULT_LIMIT``）。命中数超过上限时只保留前 ``limit`` 条，
并把 ``truncated`` 置为 ``True``、``total`` 记为截断前的命中总数；调用方必须
自己决定是否提示「还有更多」，本模块不假装结果完整。

国际化
------
``I18N_ENTRIES`` 是本模块用到的全部用户可见文案（``key -> 十语种``），本批
**不修改**任何 i18n 文件，只交词条块。``Suggestion.message_key`` 与
``SuggestResult.message_key`` 可直接交给 ``t()``；截断提示单独用
``I18N_KEY_TRUNCATED``，参数为 ``{"shown": len(result), "total": result.total}``。
占位符跨语种一致，由测试按 ``string.Formatter`` 校验。

边界
----
- 混合文本（例如 ``工具tools``）按「CJK 字符是否占非空白字符的至少一半」判定；
  不是纯 CJK 就退回编辑距离。两条尺子只在**查询与候选都是 CJK 为主**时同时启用。
- 非字符串候选直接跳过，不做 ``str()`` 转换——把对象 ``repr`` 成建议只会制造噪音。
- 本批仅在 Windows 实跑（``runtime/winpython``）；代码不含任何平台分支。

零第三方依赖，纯标准库。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

__all__ = [
    "DEFAULT_LIMIT",
    "KIND_EDIT",
    "KIND_CJK",
    "REASON_MATCHED",
    "REASON_NO_CANDIDATE",
    "REASON_BELOW_THRESHOLD",
    "REASON_NO_QUERY",
    "I18N_KEY_DID_YOU_MEAN",
    "I18N_KEY_TRUNCATED",
    "I18N_KEY_NO_MATCH",
    "I18N_ENTRIES",
    "Suggestion",
    "SuggestResult",
    "normalize_name",
    "is_cjk_text",
    "max_edit_distance",
    "edit_distance",
    "edit_cost",
    "cjk_similarity",
    "cjk_distance",
    "suggest",
]

# ── 可调常量：全部是模块级，便于调用方读取但不可在运行时被悄悄改写 ──
DEFAULT_LIMIT = 3
#: 编辑距离命中后的最低相似度（1 - cost / 归一化最长长度）。
MIN_EDIT_SCORE = 0.5
#: CJK 较长词的最低相似度（Dice × 长度比）。
CJK_MIN_SCORE = 0.5
#: CJK 较短词的最低相似度（Dice × 长度比）。3 字词改 1 字后惩罚前 Dice
#: 恰为 0.5；下限低于 0.5 才能兑现「短词最多 1 处差异」。
CJK_SHORT_SCORE = 0.5
#: 前缀 / 后缀奖励只对长度 >= 4 的较短一侧生效，保护短词。
AFFIX_MIN_LEN = 4

KIND_EDIT = "edit"
KIND_CJK = "cjk"

REASON_MATCHED = ""
REASON_NO_CANDIDATE = "no_candidate"
REASON_BELOW_THRESHOLD = "below_threshold"
REASON_NO_QUERY = "no_query"

I18N_KEY_DID_YOU_MEAN = "fuzzy_suggest.did_you_mean"
I18N_KEY_TRUNCATED = "fuzzy_suggest.truncated"
I18N_KEY_NO_MATCH = "fuzzy_suggest.no_match"

#: 归一化时丢弃的分隔符；空白另行用 ``str.isspace`` 判断。
_SEPARATORS = frozenset("_-/\\.:")

#: CJK 为主判定用的码位区间：汉字（含扩展 A / 兼容区）、平假名、片假名、谚文。
_CJK_RANGES = (
    (0x3400, 0x4DBF),
    (0x4E00, 0x9FFF),
    (0xF900, 0xFAFF),
    (0x3040, 0x309F),
    (0x30A0, 0x30FF),
    (0xAC00, 0xD7AF),
    (0x20000, 0x2FA1F),
)


def _as_str(value: Any, default: str = "") -> str:
    """边界归一：极端对象的 ``__str__`` 也可能抛错，不能带崩建议引擎。"""
    if isinstance(value, str):
        return value
    if value is None:
        return default
    try:
        return str(value)
    except Exception:  # noqa: BLE001 - 建议引擎不允许因入参对象而炸
        return default


def normalize_name(text: Any) -> str:
    """比较用的归一化：``casefold`` 后去掉空白与分隔符。

    ``"Get-Tools"`` / ``"get tools"`` / ``"get_tools"`` 都得到 ``"gettools"``。
    非字符串经 ``_as_str`` 安全转换；空串 / 纯分隔符返回 ``""``。
    """
    raw = _as_str(text)
    if not raw:
        return ""
    out: List[str] = []
    for char in raw.casefold():
        if char.isspace() or char in _SEPARATORS:
            continue
        out.append(char)
    return "".join(out)


def _is_cjk_char(char: str) -> bool:
    code = ord(char)
    for low, high in _CJK_RANGES:
        if low <= code <= high:
            return True
    return False


def is_cjk_text(text: str) -> bool:
    """非空白字符中 CJK 是否至少占一半。

    纯中文 / 日文 / 韩文返回 ``True``；拉丁、西里尔、混合文本（CJK 未过半）
    返回 ``False``。空文本返回 ``False``。
    """
    if not isinstance(text, str) or not text:
        return False
    total = 0
    cjk = 0
    for char in text:
        if char.isspace():
            continue
        total += 1
        if _is_cjk_char(char):
            cjk += 1
    return total > 0 and cjk * 2 >= total


def max_edit_distance(length: int) -> int:
    """按长度返回允许的最大差异数（写死的表，见模块 docstring）。

    短词（``<= 3``）最多 1 处差异：再放宽会让 ``cat`` 命中大量无关三字词。
    阈值比较时传入**较短一侧**的长度，避免长候选借长度优势吸走短查询。
    """
    if length <= 3:
        return 1
    if length <= 6:
        return 2
    if length <= 12:
        return 3
    return 4


def _levenshtein(left: str, right: str) -> int:
    """经典两行动态规划编辑距离（不做任何奖励）。"""
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)
    previous = list(range(len(right) + 1))
    for i, left_char in enumerate(left, 1):
        current = [i]
        for j, right_char in enumerate(right, 1):
            cost = 0 if left_char == right_char else 1
            current.append(min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + cost,
            ))
        previous = current
    return previous[-1]


def _affix_bonus(left: str, right: str) -> int:
    """前缀 / 后缀奖励：较短一侧是较长一侧的完整词根时，减 1 次编辑。

    仅当较短一侧长度 >= ``AFFIX_MIN_LEN`` 才生效；原始距离 <= 1 时不奖励，
    以免把 ``get_tool`` 与 ``get_tools`` 这种真实差异抹平成 0。
    """
    if not left or not right:
        return 0
    if len(left) <= len(right):
        shorter, longer = left, right
    else:
        shorter, longer = right, left
    if len(shorter) < AFFIX_MIN_LEN:
        return 0
    if longer.startswith(shorter) or longer.endswith(shorter):
        return 1
    return 0


def edit_distance(left: str, right: str) -> int:
    """原始字符串之间的真 Levenshtein，不做归一化、不做奖励。

    ``distance == 0`` 当且仅当 ``left == right``。它只回答「原始拼写差多少次
    编辑」，不参与阈值与排序；命中判定请用 ``edit_cost``。
    ``gettools`` 与 ``get_tools`` 在这里是 1，因为确实多了一个下划线。
    """
    return _levenshtein(left, right)


def edit_cost(left: str, right: str) -> int:
    """匹配用的加权代价；入参必须已 ``normalize_name``。

    在归一化串的编辑距离上应用前后缀奖励：``gettools`` / ``get_tools`` 归一后
    相同，代价 0；``tools`` 是 ``gettools`` 的后缀，原始距离 3 奖励 1 后为 2；
    ``get_tool`` / ``get_tools`` 原始距离 1，不奖励，仍为 1。

    **阈值只认这个 ``cost``**，``edit_distance`` 不参与判定。
    """
    if left == right:
        return 0
    raw = _levenshtein(left, right)
    if raw <= 1:
        return raw
    return max(0, raw - _affix_bonus(left, right))


def _bigram_counts(text: str) -> Dict[str, int]:
    """CJK 二元组计数；单字文本退化为该字本身的一元组。"""
    chars = [char for char in text if not char.isspace()]
    if not chars:
        return {}
    if len(chars) == 1:
        return {chars[0]: 1}
    counts: Dict[str, int] = {}
    for index in range(len(chars) - 1):
        gram = chars[index] + chars[index + 1]
        counts[gram] = counts.get(gram, 0) + 1
    return counts


def _cjk_stats(left: str, right: str) -> Tuple[int, int, int]:
    """返回 (重合二元组数, 左侧二元组总数, 右侧二元组总数)。"""
    left_counts = _bigram_counts(left)
    right_counts = _bigram_counts(right)
    overlap = 0
    for gram, count in left_counts.items():
        other = right_counts.get(gram, 0)
        if other:
            overlap += min(count, other)
    return overlap, sum(left_counts.values()), sum(right_counts.values())


def _char_len(text: str) -> int:
    """非空白字符数；CJK 的长度惩罚按它算，避免空格影响。"""
    return sum(1 for char in text if not char.isspace())


def _dice_coefficient(left: str, right: str) -> float:
    """原始 Dice 系数：``2 * 重合 / (|A| + |B|)``，不做长度惩罚。"""
    overlap, size_left, size_right = _cjk_stats(left, right)
    total = size_left + size_right
    if total == 0:
        return 0.0
    return 2.0 * overlap / total


def cjk_similarity(left: str, right: str) -> float:
    """排序 / 阈值用的 CJK 相似度：``Dice * 长度比``，取值 ``0.0 ~ 1.0``。

    原始 Dice 会系统性抬高短候选：分母 ``|A|+|B|`` 在短候选上更小，共享一个
    二元组就能拿到高分（``工具条`` -> ``工具`` 是 0.667，同长的 ``工具栏``
    只有 0.5），于是「越短越像」。乘上 ``min(字符数)/max(字符数)`` 惩罚长度差
    后，同长候选不再吃亏；短候选若重合度显著更高，仍可凭分数胜出，因此这不是
    简单的「长度优先」。

    由此产生结构性不可达区间：长度比过小时分数上限低于阈值，候选再像也不会
    命中；推导与具体数字见模块 docstring。
    """
    base = _dice_coefficient(left, right)
    if base <= 0.0:
        return 0.0
    size_left = _char_len(left)
    size_right = _char_len(right)
    if size_left == 0 or size_right == 0:
        return 0.0
    return base * min(size_left, size_right) / max(size_left, size_right)


def cjk_distance(left: str, right: str) -> int:
    """二元组对称差折半上取整，近似为「字符级差异数」。

    一次字符替换最多破坏两个二元组，因此不能直接把对称差当字符差异；
    ``(对称差 + 1) // 2`` 把 2 个二元组的差折算成 1 处字符差。
    """
    overlap, size_left, size_right = _cjk_stats(left, right)
    symmetric = size_left + size_right - 2 * overlap
    return (symmetric + 1) // 2


@dataclass(frozen=True)
class Suggestion:
    """一条建议。

    ``original``  候选集里的**原始字符串**（绝不回显归一化结果）；
    ``distance``  原始查询串与原始候选串之间的真 Levenshtein，只做展示；
                   ``distance == 0`` 当且仅当两串完全相同；
    ``cost``      阈值与排序实际使用的加权代价（归一化 + 前后缀奖励；
                   CJK 为二元组近似字符差）；
    ``score``     归一化相似度，``0.0 ~ 1.0``，越大越像；只在同一 ``kind``
                   内部可比（编辑尺与 CJK 尺量纲不同，见模块 docstring）；
    ``kind``      ``"edit"`` 或 ``"cjk"``，说明这条建议由哪把尺子产出。
    """

    original: str
    distance: int
    cost: int
    score: float
    kind: str = KIND_EDIT

    @property
    def message_key(self) -> str:
        """i18n 词条 key（本模块不负责翻译）。"""
        return I18N_KEY_DID_YOU_MEAN

    @property
    def message_params(self) -> Dict[str, str]:
        """``{name}`` 取原始候选名，跨语种同名同义。"""
        return {"name": self.original}

    def to_dict(self) -> Dict[str, Any]:
        """扁平化，便于日志 / 事件序列化（新对象，不含引用）。"""
        return {
            "original": self.original,
            "distance": self.distance,
            "cost": self.cost,
            "score": self.score,
            "kind": self.kind,
        }


class SuggestResult(List[Suggestion]):
    """建议列表（``list`` 子类），附带 ``reason`` / ``truncated`` / ``total``。

    继承 ``list`` 是为了让「候选集为空返回 ``[]``」这件事在调用方那里直接成立：
    ``result == []``、``len(result) == 0``、``for item in result`` 都按列表工作，
    同时还能读到 ``reason`` 等元数据，不必为了一个 reason 把返回值改成字典。
    """

    def __init__(
        self,
        items: Iterable[Suggestion] = (),
        *,
        reason: str = REASON_MATCHED,
        truncated: bool = False,
        query: str = "",
        limit: int = DEFAULT_LIMIT,
        total: int = 0,
    ) -> None:
        super().__init__(items)
        self.reason = reason
        self.truncated = truncated
        self.query = query
        self.limit = limit
        self.total = total

    @property
    def suggestions(self) -> List[Suggestion]:
        """列表副本，方便调用方做不可变快照。"""
        return list(self)

    @property
    def message_key(self) -> str:
        """空结果为 ``no_match``，否则用 ``did_you_mean``（逐条建议）。"""
        return I18N_KEY_NO_MATCH if not self else I18N_KEY_DID_YOU_MEAN

    @property
    def message_params(self) -> Dict[str, str]:
        if not self:
            return {"query": self.query}
        return {"name": self[0].original}

    def to_dict(self) -> Dict[str, Any]:
        """扁平化；``suggestions`` 是新的列表，元素也是新的字典。"""
        return {
            "suggestions": [item.to_dict() for item in self],
            "reason": self.reason,
            "truncated": self.truncated,
            "query": self.query,
            "limit": self.limit,
            "total": self.total,
        }


def _check_limit(limit: Any) -> int:
    """上限必须是 >= 1 的整数；``bool`` 不算整数。"""
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError("limit must be a positive integer")
    if limit < 1:
        raise ValueError("limit must be >= 1")
    return limit


def _clean_candidates(candidates: Any) -> List[Tuple[str, str]]:
    """过滤出可比较的候选：只接受非空字符串，返回 ``(原始写法, 归一化)``。

    裸字符串视为单个候选，而不是逐字符拆开；``None`` / 不可迭代对象返回空表。
    不修改入参，也不对候选做 ``str()`` 转换。
    """
    if candidates is None:
        return []
    if isinstance(candidates, str):
        candidates = (candidates,)
    try:
        iterator = iter(candidates)
    except TypeError:
        return []
    out: List[Tuple[str, str]] = []
    for item in iterator:
        if not isinstance(item, str):
            continue
        normalized = normalize_name(item)
        if normalized:
            out.append((item, normalized))
    return out


def _match_edit(query: str, candidate: str) -> Optional[Tuple[int, float]]:
    """编辑距离尺子；阈值只认 ``edit_cost``，``distance`` 不参与判定。"""
    cost = edit_cost(query, candidate)
    allowed = max_edit_distance(min(len(query), len(candidate)))
    if cost > allowed:
        return None
    longest = max(len(query), len(candidate))
    if longest == 0:
        return None
    score = 1.0 - cost / longest
    if score < MIN_EDIT_SCORE:
        return None
    return cost, score


def _match_cjk(query: str, candidate: str) -> Optional[Tuple[int, float]]:
    """二元组尺子；没有共同二元组或未达阈值返回 ``None``。"""
    overlap, size_query, size_candidate = _cjk_stats(query, candidate)
    if overlap <= 0:
        return None
    cost = (size_query + size_candidate - 2 * overlap + 1) // 2
    shortest = min(_char_len(query), _char_len(candidate))
    if shortest == 0 or cost > max_edit_distance(shortest):
        return None
    score = cjk_similarity(query, candidate)
    floor = CJK_SHORT_SCORE if shortest <= 3 else CJK_MIN_SCORE
    if score < floor:
        return None
    return cost, score


def suggest(
    query: Any,
    candidates: Any = (),
    *,
    limit: int = DEFAULT_LIMIT,
) -> SuggestResult:
    """在 ``candidates`` 中找与 ``query`` 足够像的名字。

    参数
    ----
    query       用户输入的原始字符串（非字符串经安全转换；空则 ``no_query``）；
    candidates  候选名集合，只接受字符串，裸字符串视为单个候选；
    limit       最多返回条数，默认 3，必须 >= 1。

    返回
    ----
    ``SuggestResult``：``list`` 子类，空结果就是 ``[]``；额外带 ``reason``
    （``""`` / ``no_candidate`` / ``below_threshold`` / ``no_query``）、
    ``truncated``、``total``、``limit``、``query``。排序键为
    ``(kind_rank, -score, original)``：本命尺子优先，同尺同分按 ``original``
    升序；结果与候选输入顺序、哈希种子无关。

    输入不被修改：查询与候选都只读，返回的 ``original`` 是候选里的原字符串。
    每条建议的 ``distance`` 是原始串真 Levenshtein（只展示），``cost`` 是阈值
    与排序实际使用的加权代价；**阈值只看 ``cost``**。
    """
    checked_limit = _check_limit(limit)
    raw_query = _as_str(query)
    normalized_query = normalize_name(raw_query)

    if not normalized_query:
        return SuggestResult(
            reason=REASON_NO_QUERY,
            query=raw_query,
            limit=checked_limit,
        )

    pool = _clean_candidates(candidates)
    if not pool:
        return SuggestResult(
            reason=REASON_NO_CANDIDATE,
            query=raw_query,
            limit=checked_limit,
        )

    cjk_query = is_cjk_text(normalized_query)
    # 同一归一化名只留字典序最小的原始写法作为代表元：结果与候选顺序无关，
    # 也不会出现两条「看起来完全一样」的建议。
    representatives: Dict[str, str] = {}
    for original, normalized in pool:
        current = representatives.get(normalized)
        if current is None or original < current:
            representatives[normalized] = original

    scored: List[Suggestion] = []
    for normalized, original in sorted(representatives.items(),
                                       key=lambda pair: pair[1]):
        if cjk_query and is_cjk_text(normalized):
            hit = _match_cjk(normalized_query, normalized)
            kind = KIND_CJK
        else:
            hit = _match_edit(normalized_query, normalized)
            kind = KIND_EDIT
        if hit is None:
            continue
        cost, score = hit
        scored.append(Suggestion(
            original=original,
            distance=edit_distance(raw_query, original),
            cost=cost,
            score=score,
            kind=kind,
        ))

    # 两种 kind 的 score 不是同一把尺子：先按 kind 分组（CJK 尺优先），再在
    # 同尺内部按 score 降序、original 升序。非 CJK 查询只有编辑尺，
    # kind_rank 恒为 1，等价于只按 (-score, original) 排序。
    scored.sort(key=lambda item: (
        0 if item.kind == KIND_CJK else 1,
        -item.score,
        item.original,
    ))
    total = len(scored)
    truncated = total > checked_limit
    items = scored[:checked_limit]
    reason = REASON_MATCHED if items else REASON_BELOW_THRESHOLD
    return SuggestResult(
        items,
        reason=reason,
        truncated=truncated,
        query=raw_query,
        limit=checked_limit,
        total=total,
    )


# ── 词条块（待并入 i18n_data/*.py；本批不改任何 i18n 文件）────────
#: 十语种齐全，占位符跨语种一致；``key`` 与 ``message_key`` 一一对应。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    I18N_KEY_DID_YOU_MEAN: {
        "zh": "你是不是想用 {name}？",
        "en": "Did you mean {name}?",
        "ja": "{name} のことを指していますか？",
        "ko": "{name} 을(를) 말씀하시는 건가요?",
        "es": "¿Quisiste decir {name}?",
        "fr": "Vouliez-vous dire {name} ?",
        "de": "Meinten Sie {name}?",
        "ru": "Возможно, вы имели в виду {name}?",
        "pt": "Você quis dizer {name}?",
        "zh-TW": "你是不是想用 {name}？",
    },
    I18N_KEY_TRUNCATED: {
        "zh": "仅显示前 {shown} 条相近候选，共 {total} 条",
        "en": "Showing the first {shown} close matches out of {total}",
        "ja": "類似候補 {total} 件のうち、先頭 {shown} 件のみ表示しています",
        "ko": "유사 후보 {total}개 중 처음 {shown}개만 표시합니다",
        "es": "Se muestran las primeras {shown} coincidencias de {total}",
        "fr": "Affichage des {shown} premières correspondances sur {total}",
        "de": "Es werden die ersten {shown} von {total} ähnlichen Treffern angezeigt",
        "ru": "Показаны первые {shown} из {total} похожих вариантов",
        "pt": "Mostrando as primeiras {shown} de {total} correspondências",
        "zh-TW": "僅顯示前 {shown} 條相近候選，共 {total} 條",
    },
    I18N_KEY_NO_MATCH: {
        "zh": "没有找到与 {query} 相近的名称",
        "en": "No name close to {query} was found",
        "ja": "{query} に近い名前は見つかりませんでした",
        "ko": "{query} 와(과) 유사한 이름을 찾지 못했습니다",
        "es": "No se encontró ningún nombre parecido a {query}",
        "fr": "Aucun nom proche de {query} n'a été trouvé",
        "de": "Kein ähnlicher Name zu {query} gefunden",
        "ru": "Похожее на {query} имя не найдено",
        "pt": "Nenhum nome parecido com {query} foi encontrado",
        "zh-TW": "沒有找到與 {query} 相近的名稱",
    },
}
