# -*- coding: utf-8 -*-
"""教训内容库：只追加的「症状 / 原因 / 修法 / 证据」，下次先召回先用。

定位
----
把一次失败（或一处用户纠正）的**内容**沉淀下来：出了什么症状、根因是什么、
当时怎么修、证据在哪。下次遇到同类问题时，``recall`` 按标签 / 关键词 / 主体
召回，并同时交回分数、命中方式与证据，不允许只给一句「大概就是这个原因」。

与 ``core/failure_ledger.py`` 的边界（硬约束，两边不互相替代）
--------------------------------------------------------------
``failure_ledger`` 管的是**次数、冷却窗口、现在能不能重试**：它回答
「这个主体失败了几次、还要等多久、状态是 ``unseen`` / ``cooling`` / ``ready``
中的哪一个」。本模块管的是**内容**：``symptom`` / ``cause`` / ``fix`` /
``evidence``。因此：

  · 本模块**不实现冷却计时**，没有 ``cooldown_s``，没有到期判定；
  · 本模块**不实现重试判定**，没有 ``status`` / ``ready`` / ``unseen`` 三态；
  · 时间戳只用于记录「首次/最近一次出现」，不参与任何等待或退避计算。

同一条失败可以同时进两个库：``failure_ledger`` 记「第 3 次失败、冷却 30 秒」，
本模块记「症状是连接被重置、根因是代理未启动、修法是先起代理、证据是日志行」。
两边各管一段，避免「次数」和「内容」混成同一套语义。

只追加（append-only）
---------------------
同一 ``subject`` 允许多条记录；每次 ``append`` 只把新条目**追加**到历史末尾，
不修改、不删除任何既有条目。``occurrences`` 的语义是**写入当时该 subject 的
累计次数**，不是「这条教训本身发生了 N 次」：同 subject 连写三次，三条历史
条目的 ``occurrences`` 依次为 1 / 2 / 3，而不是都等于 3。要拿「这个 subject
一共出现几次、首次/最近一次是什么时候」，读 :meth:`LessonStore.summary`；
聚合视图的 ``occurrences`` 才是 3。

字段与两类空值
--------------
每条记录：``subject`` / ``symptom`` / ``cause`` / ``fix`` / ``evidence`` /
``tags`` / ``first_at`` / ``last_at`` / ``occurrences``。``first_at`` 与
``last_at`` **挂在每个条目上**：首条 ``first_at == last_at == 首次 at``；
后续条目复制首条的 ``first_at``，只把本条 ``last_at`` 推新。聚合视图
:class:`LessonSummary` 的 ``first_at`` / ``last_at`` 是现算的派生值，不反向
写回历史。

  · ``evidence`` 是字符串元组，允许空元组 ``()``，表示「这次没有证据」；
  · ``tags`` 是 ``frozenset``；``None`` 表示「调用方没有声明标签」，
    ``frozenset()`` 表示「明确声明：这条没有标签」。两者不是一回事，
    快照里分别输出 ``None`` 与 ``[]``。

时间注入
--------
``at`` 是必填关键字参数，模块内部**不 import ``time``**，不读墙上时钟，也不读
单调时钟。没有调用方给的 ``at`` 就无法写 ``first_at`` / ``last_at``；替调用方
读时钟等于把不可复现伪装成事实。同一 ``subject`` 的追加要求
``at >= 上一条.last_at``。时间回拨属于环境异常，不是「这条教训不成立」，但本
模块选择**拒绝追加**：一旦允许回拨写入，``first_at`` / ``last_at`` 的单调语义
与聚合视图会失真。调用方不会静默丢数据——``AppendResult.ok`` 为 ``False``、
``reason`` 为 ``clock_backwards``、``entry`` 为 ``None``、``history_length``
仍是追加前的条数，且带 ``message_key``；确认教训必须保留时，请用修正后的
``at``（例如 ``max(now, last_at)``）重试，或换一个更具体的 ``subject``。

检索的两把尺子
--------------
三个通道现在都用**检索词级覆盖率**（命中检索词数 / 检索词总数 × 10000），
数值区间同为 ``0..10000``、单位同为「检索词」，所以**不是「量纲不同不可比」**：

  · ``subject``：分子 = 作为子串出现在 ``subject`` 里的查询词数；
    分母 = 查询词总数（``_tokenize`` 的输出；CJK 连续段算一个词）。
  · ``tag``：分子 = 精确出现在任一 tag 里的查询词数（tag 先按同一套词法拆词）；
    分母 = 查询词总数。
  · ``keyword``：分子 = 出现在 symptom/cause/fix 正文里的检索词数；
    分母 = 检索词总数（``_tokenize`` 的词；长度 >= 2 的纯 CJK 段**替换**为
    相邻二元组，整段不再重复计入分母，所以「连接超时」是 3 个词而非 4 个）。

既然可比，为什么 keyword 10000 仍排在 tag 6666 之后？理由是**有意的类别先验**，
不是「不能比」：产品上选择让 ``subject`` 先赢、``tag`` 次之、``keyword`` 最后。
类别内再按分数降序、``occurrences`` 降序与 ``subject`` 升序兜底。若未来要改成
「纯分数排序」，必须先重做三通道的标定，不能直接删掉类别秩。另需注意：CJK
keyword 的检索词清单含二元组，和 subject/tag 的词清单并不完全相同，所以
「keyword 10000」与「subject 10000」数值相等但证据强度不等——这也是保留类别
先验的原因之一，而不是「数值不可比」。

``min_score`` 默认 6000 基点是**未标定的经验值**（没有标注集，也没有离线
评测支撑），含义是「至少覆盖查询的 60%」。调用方可以按场景覆盖；``0`` 表示
全收，``None`` 不是 0，会作为非法值抛出 :class:`LessonConfigError`。

低于阈值的候选全部丢弃，返回空列表 + ``reason`` 为 ``below_threshold``，
**绝不**拿「分数最高的那一条」凑数。查询为空串返回 ``empty_query``；
``query=None`` 是调用方没给查询，直接 ``TypeError``，不许把它当成「查全部」。
空查询与纯标点查询在进入计分前就被 ``if not tokens`` 拦下，``_keyword_score``
本身也有 ``if not terms: return 0``，不存在 ``0/0``，也没有用
``try/except ZeroDivisionError`` 兜底丢原因。

中文检索（已知限制）
--------------------
``re`` 只做**词法归一化**：:data:`_SPLIT_RE` 以「非 ASCII 字母数字且非 CJK」
为分隔符切词，所以 CJK 连续段会被完整保留，不会按 ASCII 规则切成空串。
``subject`` 与 ``tag`` 走整段/整标签匹配；``keyword`` 把长度 >= 2 的纯 CJK
段**替换**为其相邻二元组（如「连接超时」→ 连接/接超/超时），非 CJK 词原样
保留，按这个检索词清单算覆盖率——整段**不**再额外计入分母。因此纯中文查询
**可用**，但它不是词典分词：不做同义词，不做词性/停用词处理。

这是**有意的保守化**：一个共享二元组只算部分证据，默认阈值 6000 不放行。
以 4 字查询「连接超时」命中 3 个二元组为例：

  · 正文完整含「连接超时」→ 3/3 = 10000；
  · 正文只含「连接」→ 1/3 = 3333，低于 6000 → ``below_threshold``；
  · 正文只含「连接被重置」→ 同样 1/3 = 3333；
  · 反过来用「连接被重置」查正文「连接超时」→ 1/4 = 2500。

若调用方明确接受这种弱重合，可把 ``min_score`` 降到 3333（4 字查询、共享
一个二元组）；3 字查询对应 1/2 = 5000，5 字查询对应 1/4 = 2500。默认值不
自动放宽：宁可漏召回，也不把「只共享一个词」硬说成「就是这个原因」。

**表态**：默认阈值下「连接超时」召回不到只共享「连接」的教训，是有意的保守化，
不是缺陷；本轮修掉的是另一个副作用——二元组曾把整段重复计入分母（4 个检索词），
现在「连接超时」只算 3 个。想放宽就显式调 ``min_score``，别改默认值。

零第三方依赖，纯标准库；本批仅 Windows 实跑，其余平台同一份代码。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple

__all__ = [
    "REASON_OK", "REASON_EMPTY_QUERY", "REASON_EMPTY_STORE",
    "REASON_NO_MATCH", "REASON_BELOW_THRESHOLD", "REASON_APPENDED",
    "REASON_BAD_SUBJECT", "REASON_BAD_SYMPTOM", "REASON_BAD_CAUSE",
    "REASON_BAD_FIX", "REASON_BAD_EVIDENCE", "REASON_BAD_TAGS",
    "REASON_BAD_AT", "REASON_CLOCK_BACKWARDS", "REASON_BAD_MIN_SCORE",
    "REASON_CODES", "MATCH_KINDS", "MATCH_RANK", "SCORE_SCALE",
    "DEFAULT_MIN_SCORE", "LANG_KEYS", "MESSAGE_KEYS",
    "LessonConfigError", "LessonEntry", "LessonSummary", "AppendResult",
    "RecallHit", "RecallResult", "LessonStore", "format_message",
    "I18N_ENTRIES",
]

# ── 稳定机器码：可断言、可写日志，不是给用户看的文案 ─────────────
REASON_OK = "ok"
REASON_EMPTY_QUERY = "empty_query"
REASON_EMPTY_STORE = "empty_store"
REASON_NO_MATCH = "no_match"
REASON_BELOW_THRESHOLD = "below_threshold"
REASON_APPENDED = "appended"

REASON_BAD_SUBJECT = "bad_subject"
REASON_BAD_SYMPTOM = "bad_symptom"
REASON_BAD_CAUSE = "bad_cause"
REASON_BAD_FIX = "bad_fix"
REASON_BAD_EVIDENCE = "bad_evidence"
REASON_BAD_TAGS = "bad_tags"
REASON_BAD_AT = "bad_at"
REASON_CLOCK_BACKWARDS = "clock_backwards"
REASON_BAD_MIN_SCORE = "bad_min_score"

REASON_CODES = (
    REASON_OK, REASON_EMPTY_QUERY, REASON_EMPTY_STORE, REASON_NO_MATCH,
    REASON_BELOW_THRESHOLD, REASON_APPENDED, REASON_BAD_SUBJECT,
    REASON_BAD_SYMPTOM, REASON_BAD_CAUSE, REASON_BAD_FIX, REASON_BAD_EVIDENCE,
    REASON_BAD_TAGS, REASON_BAD_AT, REASON_CLOCK_BACKWARDS,
    REASON_BAD_MIN_SCORE,
)

# ── 检索类别与两把尺子的常量 ───────────────────────────────────
MATCH_KINDS = ("subject", "tag", "keyword")
MATCH_RANK = {"subject": 0, "tag": 1, "keyword": 2}
SCORE_SCALE = 10000                 # 万分位基点：整数比较，不用浮点四舍五入
DEFAULT_MIN_SCORE = 6000            # 未标定经验值：至少覆盖查询 60%，可覆盖

#: 语种键与 ``xlly_harness/i18n.py`` 的 ``LANGS`` 一致（含 ``zh-TW``）。
LANG_KEYS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

MESSAGE_KEYS = {
    REASON_OK: "core.lesson_store.reason.ok",
    REASON_EMPTY_QUERY: "core.lesson_store.reason.empty_query",
    REASON_EMPTY_STORE: "core.lesson_store.reason.empty_store",
    REASON_NO_MATCH: "core.lesson_store.reason.no_match",
    REASON_BELOW_THRESHOLD: "core.lesson_store.reason.below_threshold",
    REASON_APPENDED: "core.lesson_store.reason.appended",
    REASON_BAD_SUBJECT: "core.lesson_store.error.bad_subject",
    REASON_BAD_SYMPTOM: "core.lesson_store.error.bad_symptom",
    REASON_BAD_CAUSE: "core.lesson_store.error.bad_cause",
    REASON_BAD_FIX: "core.lesson_store.error.bad_fix",
    REASON_BAD_EVIDENCE: "core.lesson_store.error.bad_evidence",
    REASON_BAD_TAGS: "core.lesson_store.error.bad_tags",
    REASON_BAD_AT: "core.lesson_store.error.bad_at",
    REASON_CLOCK_BACKWARDS: "core.lesson_store.error.clock_backwards",
    REASON_BAD_MIN_SCORE: "core.lesson_store.error.bad_min_score",
}

_SPLIT_RE = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff]+")


class LessonConfigError(ValueError):
    """类型级配置错误：只带机器码与原始值，不拼自然语言句子。

    直接构造 :class:`LessonEntry` 时抛出；:class:`LessonStore` 的公开写方法
    把同类问题折成 ``ok=False`` 的结构化结果，不让异常穿过调用边界。
    """

    def __init__(self, reason: str, value: Any = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.value = value

    def __str__(self) -> str:  # pragma: no cover - 仅调试输出
        return "%s: %r" % (self.reason, self.value)


# ── 入参校验：返回空串表示通过，否则返回稳定错误码 ───────────────
def _text_error(field_name: str, value: Any) -> str:
    """非空 ``str`` 校验；只判类型与是否全空白，不做任何改写。"""
    if isinstance(value, str) and value.strip():
        return ""
    return "bad_" + field_name


def _int_error(field_name: str, value: Any, minimum: int = 0,
               maximum: Optional[int] = None) -> str:
    """``int`` 校验：拒绝 ``bool``、浮点、数字字符串，并检查上下界。"""
    if isinstance(value, bool) or not isinstance(value, int):
        return "bad_" + field_name
    if value < minimum:
        return "bad_" + field_name
    if maximum is not None and value > maximum:
        return "bad_" + field_name
    return ""


def _timestamp_error(field_name: str, value: Any) -> str:
    """时间戳校验：接受有限 ``int`` / ``float``，拒绝 ``bool`` / ``NaN`` / ``inf``。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "bad_" + field_name
    if not math.isfinite(float(value)):
        return "bad_" + field_name
    return ""


def _evidence_error(value: Any) -> str:
    """证据必须是字符串元组（可为空元组），拒绝列表 / 单串 / ``None``。"""
    if not isinstance(value, tuple):
        return REASON_BAD_EVIDENCE
    for item in value:
        if not (isinstance(item, str) and item.strip()):
            return REASON_BAD_EVIDENCE
    return ""


def _tags_error(value: Any) -> str:
    """标签必须是 ``frozenset`` 或 ``None``；``set`` / ``list`` 一律拒绝。"""
    if value is None:
        return ""
    if not isinstance(value, frozenset):
        return REASON_BAD_TAGS
    for item in value:
        if not (isinstance(item, str) and item.strip()):
            return REASON_BAD_TAGS
    return ""


def _min_score_error(value: Any) -> str:
    """阈值必须是 ``0..10000`` 的整数，且拒绝 ``bool``。"""
    return _int_error("min_score", value, minimum=0, maximum=SCORE_SCALE)


def _raise_if(reason: str, value: Any) -> None:
    if reason:
        raise LessonConfigError(reason, value)


# ── 词法归一化：CJK 连续段完整保留，英文/数字按非字母数字切分 ────
def _tokenize(text: str) -> Tuple[str, ...]:
    """小写化并按非字母数字、非 CJK 的字符切词，去重且保持首次出现顺序。"""
    seen: List[str] = []
    for part in _SPLIT_RE.split(text.lower()):
        if part and part not in seen:
            seen.append(part)
    return tuple(seen)


def _is_cjk(char: str) -> bool:
    """仅判断基本 CJK 统一表意区；不做扩展区/兼容区判断。"""
    return "\u4e00" <= char <= "\u9fff"


def _keyword_terms(tokens: Tuple[str, ...]) -> Tuple[str, ...]:
    """关键词检索词：纯 CJK 段（>=2 字）展开为相邻二元组，其余保留原词。

    中文没有空格，整段匹配只能命中完全相同的短语。只用二元组、不再把整段
    重复计入分母：完整短语仍然拿满分（每个二元组都命中），部分重合则按
    共享二元组占比计分，避免「1 个共享词 / 4 个检索词」这种分母虚高。
    """
    terms: List[str] = []
    for token in tokens:
        if len(token) >= 2 and all(_is_cjk(char) for char in token):
            for index in range(len(token) - 1):
                gram = token[index:index + 2]
                if gram not in terms:
                    terms.append(gram)
            continue
        if token not in terms:
            terms.append(token)
    return tuple(terms)


@dataclass(frozen=True)
class LessonEntry:
    """一条不可变的教训记录（历史条目永远不会被原地修改）。

    ``first_at`` 是该 ``subject`` 第一次出现的时间；同 subject 的后续条目复制
    同一个 ``first_at``，只把 ``last_at`` 推新。``occurrences`` 是**写入当时
    该 subject 的累计次数**（第 1/2/3 条分别是 1/2/3），不是「这条教训本身
    发生了 N 次」。**本字段是写入当时的历史快照，不是该条目的频次；对同一
    subject 的多条记录求本字段之和没有意义（1+2+3=6，而真实总次数是 3）。**
    要读当前总数请用 :meth:`LessonStore.summary`。
    """

    subject: str
    symptom: str
    cause: str
    fix: str
    first_at: float
    last_at: float
    occurrences: int
    evidence: Tuple[str, ...] = ()
    tags: Optional[frozenset] = None

    def __post_init__(self) -> None:
        for name in ("subject", "symptom", "cause", "fix"):
            value = getattr(self, name)
            _raise_if(_text_error(name, value), value)
        _raise_if(_evidence_error(self.evidence), self.evidence)
        _raise_if(_tags_error(self.tags), self.tags)
        _raise_if(_timestamp_error("first_at", self.first_at), self.first_at)
        _raise_if(_timestamp_error("last_at", self.last_at), self.last_at)
        if float(self.first_at) > float(self.last_at):
            raise LessonConfigError(REASON_CLOCK_BACKWARDS, self.first_at)
        _raise_if(_int_error("occurrences", self.occurrences, minimum=1),
                  self.occurrences)

    def to_dict(self) -> Dict[str, Any]:
        """固定字段顺序的新字典；``tags`` 用 ``None`` / 排序列表区分两类空值。"""
        tags = None if self.tags is None else sorted(self.tags)
        return {
            "subject": self.subject,
            "symptom": self.symptom,
            "cause": self.cause,
            "fix": self.fix,
            "evidence": list(self.evidence),
            "tags": tags,
            "first_at": self.first_at,
            "last_at": self.last_at,
            "occurrences": self.occurrences,
        }


@dataclass(frozen=True)
class LessonSummary:
    """派生聚合视图：只读，不参与历史条目的存储。"""

    subject: str
    first_at: float
    last_at: float
    occurrences: int
    tags: Optional[frozenset]
    evidence: Tuple[str, ...]
    latest: LessonEntry

    def to_dict(self) -> Dict[str, Any]:
        tags = None if self.tags is None else sorted(self.tags)
        return {
            "subject": self.subject,
            "first_at": self.first_at,
            "last_at": self.last_at,
            "occurrences": self.occurrences,
            "tags": tags,
            "evidence": list(self.evidence),
        }


@dataclass(frozen=True)
class AppendResult:
    """``append`` 的结构化结果；失败时不追加任何历史条目。"""

    ok: bool
    reason: str
    subject: str = ""
    entry: Optional[LessonEntry] = None
    occurrences: int = 0
    history_length: int = 0
    message_key: str = ""
    message_params: Mapping[str, Any] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.message_params is None:
            object.__setattr__(self, "message_params", {})


@dataclass(frozen=True)
class RecallHit:
    """一条召回命中：分数、命中方式、证据三者必须同时给出。"""

    subject: str
    score: int
    matched_by: str
    evidence: Tuple[str, ...]
    occurrences: int
    first_at: float
    last_at: float
    entry: LessonEntry


@dataclass(frozen=True)
class RecallResult:
    """``recall`` 的结果：``hits`` 为空时 ``reason`` 必须说明原因。"""

    ok: bool
    reason: str
    query: str
    min_score: int
    hits: Tuple[RecallHit, ...] = ()
    considered: int = 0
    dropped: int = 0
    message_key: str = ""
    message_params: Mapping[str, Any] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.message_params is None:
            object.__setattr__(self, "message_params", {})


# ── 内部工具：错误结果、标签反转、证据去重、计分 ─────────────────
def _append_error(subject: Any, reason: str, value: Any) -> AppendResult:
    return AppendResult(
        ok=False,
        reason=reason,
        subject=subject if isinstance(subject, str) else "",
        entry=None,
        occurrences=0,
        history_length=0,
        message_key=MESSAGE_KEYS[reason],
        message_params={"value": repr(value)},
    )


def _recall_result(query: str, min_score: int, reason: str,
                   considered: int = 0, dropped: int = 0,
                   hits: Tuple[RecallHit, ...] = ()) -> RecallResult:
    params: Dict[str, Any] = {
        "query": query,
        "count": len(hits),
        "considered": considered,
        "dropped": dropped,
        "min_score": min_score,
    }
    return RecallResult(
        ok=True,
        reason=reason,
        query=query,
        min_score=min_score,
        hits=hits,
        considered=considered,
        dropped=dropped,
        message_key=MESSAGE_KEYS[reason],
        message_params=params,
    )


def _group_tags(entries: List[LessonEntry]) -> Optional[frozenset]:
    """取最近一次**已声明**的标签；``None`` 表示未声明，不覆盖更早的声明。"""
    for entry in reversed(entries):
        if entry.tags is not None:
            return entry.tags
    return None


def _group_evidence(entries: List[LessonEntry]) -> Tuple[str, ...]:
    """按记录与条目顺序合并证据并去重；空证据保持空元组。"""
    merged: List[str] = []
    seen = set()
    for entry in entries:
        for item in entry.evidence:
            if item not in seen:
                seen.add(item)
                merged.append(item)
    return tuple(merged)


def _group_body(entries: List[LessonEntry]) -> str:
    """把历史里所有症状/原因/修法拼成检索正文，跨条目也能召回。"""
    parts: List[str] = []
    for entry in entries:
        parts.append(entry.symptom)
        parts.append(entry.cause)
        parts.append(entry.fix)
    return "\n".join(parts).lower()


def _coverage_score(tokens: Tuple[str, ...], haystack: str) -> int:
    """覆盖率计分：命中词数 / 查询词数，换算成 0..10000 整数基点。"""
    if not tokens:
        return 0
    hits = 0
    for token in tokens:
        if token in haystack:
            hits += 1
    return hits * SCORE_SCALE // len(tokens)


def _tag_score(tokens: Tuple[str, ...], tags: Optional[frozenset]) -> int:
    """标签覆盖率：标签先按同一套词法拆成词，再做精确词匹配。"""
    if not tokens or not tags:
        return 0
    tag_tokens = set()
    for tag in tags:
        tag_tokens.update(_tokenize(tag))
    hits = 0
    for token in tokens:
        if token in tag_tokens:
            hits += 1
    return hits * SCORE_SCALE // len(tokens)


def _keyword_score(terms: Tuple[str, ...], body: str) -> int:
    """关键词覆盖率：命中检索词数 / 检索词总数，换算成 0..10000 整数基点。

    与 subject/tag 一样是覆盖率，不再给单词命中人为压低或抬高；低分来自
    「查询的大部分词没在正文里出现」，而不是来自词长。是否放行由阈值决定。
    """
    if not terms:
        return 0
    hits = 0
    for term in terms:
        if term in body:
            hits += 1
    return hits * SCORE_SCALE // len(terms)


def _best_match(tokens: Tuple[str, ...], terms: Tuple[str, ...], subject: str,
                tags: Optional[frozenset], body: str) -> Tuple[str, int]:
    """按类别秩从高到低选一个类别；不同类别分数不跨类比大小。"""
    subject_score = _coverage_score(tokens, subject.lower())
    if subject_score > 0:
        return "subject", subject_score
    tag_score = _tag_score(tokens, tags)
    if tag_score > 0:
        return "tag", tag_score
    keyword_score = _keyword_score(terms, body)
    if keyword_score > 0:
        return "keyword", keyword_score
    return "", 0


class LessonStore:
    """内存教训库：``subject -> [LessonEntry, ...]``，只追加、不改写历史。

    线程安全**不做承诺**（本批不加锁）：调用方若跨线程共享，请自己串行化。
    模块无 I/O、无全局状态，实例之间互不影响。
    """

    def __init__(self) -> None:
        self._history: List[LessonEntry] = []
        self._by_subject: Dict[str, List[LessonEntry]] = {}

    def __len__(self) -> int:
        return len(self._history)

    def subjects(self) -> Tuple[str, ...]:
        """按字符串排序的主体列表；不暴露内部容器。"""
        return tuple(sorted(self._by_subject))

    def history(self, subject: Optional[str] = None) -> Tuple[LessonEntry, ...]:
        """全局历史（按追加顺序）或某个 subject 的历史（按追加顺序）。"""
        if subject is None:
            return tuple(self._history)
        return tuple(self._by_subject.get(subject, ()))

    def summaries(self) -> Tuple[LessonSummary, ...]:
        """所有主体的聚合视图，按 subject 排序。"""
        return tuple(self.summary(name) for name in self.subjects())

    def summary(self, subject: str) -> Optional[LessonSummary]:
        """单个主体的聚合视图；``first_at`` / ``last_at`` / ``occurrences`` 现算。"""
        entries = self._by_subject.get(subject)
        if not entries:
            return None
        latest = entries[-1]
        return LessonSummary(
            subject=subject,
            first_at=float(entries[0].first_at),
            last_at=float(latest.last_at),
            occurrences=len(entries),
            tags=_group_tags(entries),
            evidence=_group_evidence(entries),
            latest=latest,
        )

    def append(self, subject: str, symptom: str, cause: str, fix: str, *,
               at: float, evidence: Tuple[str, ...] = (),
               tags: Optional[frozenset] = None) -> AppendResult:
        """追加一条教训；任何校验失败都不写历史。

        ``first_at`` 只在该 subject 首次出现时取 ``at``；后续条目沿用首次的
        ``first_at``，只把本条 ``last_at`` 设为 ``at``、把 ``occurrences``
        设为追加后的聚合计数。历史条目本身保持不可变。
        """
        checks = (
            (_text_error("subject", subject), subject),
            (_text_error("symptom", symptom), symptom),
            (_text_error("cause", cause), cause),
            (_text_error("fix", fix), fix),
            (_evidence_error(evidence), evidence),
            (_tags_error(tags), tags),
            (_timestamp_error("at", at), at),
        )
        for reason, value in checks:
            if reason:
                return _append_error(subject, reason, value)

        existing = self._by_subject.get(subject, [])
        at_f = float(at)
        if existing and at_f < float(existing[-1].last_at):
            return AppendResult(
                ok=False,
                reason=REASON_CLOCK_BACKWARDS,
                subject=subject,
                entry=None,
                occurrences=len(existing),
                history_length=len(self._history),
                message_key=MESSAGE_KEYS[REASON_CLOCK_BACKWARDS],
                message_params={
                    "at": at_f,
                    "last_at": float(existing[-1].last_at),
                },
            )

        first_at = float(existing[0].first_at) if existing else at_f
        entry = LessonEntry(
            subject=subject,
            symptom=symptom,
            cause=cause,
            fix=fix,
            first_at=first_at,
            last_at=at_f,
            occurrences=len(existing) + 1,
            evidence=evidence,
            tags=tags,
        )
        self._history.append(entry)
        self._by_subject.setdefault(subject, []).append(entry)
        return AppendResult(
            ok=True,
            reason=REASON_APPENDED,
            subject=subject,
            entry=entry,
            occurrences=entry.occurrences,
            history_length=len(self._history),
            message_key=MESSAGE_KEYS[REASON_APPENDED],
            message_params={
                "subject": subject,
                "occurrences": entry.occurrences,
                "first_at": entry.first_at,
                "last_at": entry.last_at,
            },
        )

    def recall(self, query: str, *,
               min_score: int = DEFAULT_MIN_SCORE) -> RecallResult:
        """按标签 / 关键词 / 主体召回；低于阈值返回空列表，不硬凑近似项。

        ``query`` 必须是字符串：空串返回 ``empty_query``；``None`` 是「没给
        查询」，直接 ``TypeError``，不当作「查全部」。
        """
        if query is None:
            raise TypeError("lesson_store.recall: query 不能为 None")
        if not isinstance(query, str):
            raise TypeError("lesson_store.recall: query 必须是 str")
        err = _min_score_error(min_score)
        if err:
            raise LessonConfigError(err, min_score)

        tokens = _tokenize(query)
        if not tokens:
            return _recall_result(query, min_score, REASON_EMPTY_QUERY)
        if not self._history:
            return _recall_result(query, min_score, REASON_EMPTY_STORE)
        terms = _keyword_terms(tokens)

        hits: List[RecallHit] = []
        considered = 0
        dropped = 0
        for subject in sorted(self._by_subject):
            entries = self._by_subject[subject]
            matched_by, score = _best_match(
                tokens, terms, subject, _group_tags(entries),
                _group_body(entries))
            if score <= 0:
                continue
            considered += 1
            if score < min_score:
                dropped += 1
                continue
            hits.append(RecallHit(
                subject=subject,
                score=score,
                matched_by=matched_by,
                evidence=_group_evidence(entries),
                occurrences=len(entries),
                first_at=float(entries[0].first_at),
                last_at=float(entries[-1].last_at),
                entry=entries[-1],
            ))

        hits.sort(key=lambda hit: (MATCH_RANK[hit.matched_by], -hit.score,
                                   -hit.occurrences, hit.subject))
        if hits:
            reason = REASON_OK
        elif dropped:
            reason = REASON_BELOW_THRESHOLD
        else:
            reason = REASON_NO_MATCH
        return _recall_result(query, min_score, reason, considered, dropped,
                              tuple(hits))

    def snapshot(self) -> Dict[str, List[Dict[str, Any]]]:
        """确定性快照：按 subject 排序，内部按追加顺序；改它不影响库。"""
        return {name: [entry.to_dict() for entry in self._by_subject[name]]
                for name in sorted(self._by_subject)}


def format_message(msg_key: str, lang: str = "zh", **params: Any) -> str:
    """从 :data:`I18N_ENTRIES` 渲染一条词条（本模块唯一的「出文案」出口）。

    第一个形参故意叫 ``msg_key`` 而不是 ``key``：调用方经常把占位符展开成
    关键字参数，若占位符叫 ``key``，形参同名会触发
    ``TypeError: got multiple values for argument 'key'``。请继续用
    ``msg_key=`` 调用。

    找不到词条时返回 ``msg_key`` 本身（机器码）；找不到语种时回退 ``zh``；
    格式化失败时原样返回模板，不吞异常再拼英文兜底。
    """
    if not isinstance(msg_key, str):
        return ""
    entry = I18N_ENTRIES.get(msg_key)
    if entry is None:
        return msg_key
    template = entry.get(lang) or entry.get("zh") or msg_key
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*.py）────────
#: 本批不改语种文件；``MESSAGE_KEYS`` 与本表 key 一一对应。
#: 占位符名称与格式说明跨语种必须一致（测试按占位符集合逐语种校验）。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.lesson_store.reason.ok": {
        "zh": "命中 {count} 条教训（查询 {query}）",
        "en": "Matched {count} lessons for query {query}",
        "ja": "クエリ {query} に {count} 件の教訓が一致しました",
        "ko": "쿼리 {query}에 교훈 {count}개가 일치했습니다",
        "es": "Se encontraron {count} lecciones para la consulta {query}",
        "fr": "{count} leçons trouvées pour la requête {query}",
        "de": "{count} Lehren für die Abfrage {query} gefunden",
        "ru": "По запросу {query} найдено уроков: {count}",
        "pt": "{count} lições encontradas para a consulta {query}",
        "zh-TW": "命中 {count} 條教訓（查詢 {query}）",
    },
    "core.lesson_store.reason.empty_query": {
        "zh": "查询为空：请给出症状、原因、修法或标签",
        "en": "Empty query: give a symptom, cause, fix, or tag",
        "ja": "クエリが空です。症状・原因・修正方法・タグのいずれかを指定してください",
        "ko": "쿼리가 비어 있습니다. 증상, 원인, 수정 방법 또는 태그를 지정하세요",
        "es": "Consulta vacía: indique un síntoma, causa, solución o etiqueta",
        "fr": "Requête vide : indiquez un symptôme, une cause, un correctif ou un tag",
        "de": "Leere Abfrage: Symptom, Ursache, Lösung oder Tag angeben",
        "ru": "Пустой запрос: укажите симптом, причину, исправление или тег",
        "pt": "Consulta vazia: informe sintoma, causa, correção ou etiqueta",
        "zh-TW": "查詢為空：請給出症狀、原因、修法或標籤",
    },
    "core.lesson_store.reason.empty_store": {
        "zh": "教训库为空，暂无可召回内容",
        "en": "The lesson store is empty; nothing to recall",
        "ja": "教訓庫が空です。呼び出せる内容はありません",
        "ko": "교훈 저장소가 비어 있습니다. 불러올 내용이 없습니다",
        "es": "El almacén de lecciones está vacío; no hay nada que recuperar",
        "fr": "Le stock de leçons est vide ; rien à rappeler",
        "de": "Der Lehrenspeicher ist leer; nichts abzurufen",
        "ru": "Хранилище уроков пусто; нечего извлекать",
        "pt": "O armazenamento de lições está vazio; nada a recuperar",
        "zh-TW": "教訓庫為空，暫無可召回內容",
    },
    "core.lesson_store.reason.no_match": {
        "zh": "没有命中任何教训（查询 {query}）",
        "en": "No lessons matched the query {query}",
        "ja": "クエリ {query} に一致する教訓はありません",
        "ko": "쿼리 {query}에 일치하는 교훈이 없습니다",
        "es": "Ninguna lección coincide con la consulta {query}",
        "fr": "Aucune leçon ne correspond à la requête {query}",
        "de": "Keine Lehre passt zur Abfrage {query}",
        "ru": "Ни один урок не соответствует запросу {query}",
        "pt": "Nenhuma lição corresponde à consulta {query}",
        "zh-TW": "沒有命中任何教訓（查詢 {query}）",
    },
    "core.lesson_store.reason.below_threshold": {
        "zh": "有 {considered} 条候选，但均低于阈值 {min_score} 基点，已丢弃 {dropped} 条（查询 {query}）",
        "en": "{considered} candidates found but all below the {min_score} basis-point threshold; {dropped} dropped (query {query})",
        "ja": "{considered} 件の候補がありましたが、すべて閾値 {min_score} ベーシスポイント未満のため {dropped} 件を破棄しました（クエリ {query}）",
        "ko": "후보 {considered}개가 있었지만 모두 임계값 {min_score} 베이시스 포인트 미만이라 {dropped}개를 버렸습니다(쿼리 {query})",
        "es": "Se encontraron {considered} candidatos pero todos por debajo del umbral de {min_score} puntos base; se descartaron {dropped} (consulta {query})",
        "fr": "{considered} candidats trouvés mais tous sous le seuil de {min_score} points de base ; {dropped} écartés (requête {query})",
        "de": "{considered} Kandidaten gefunden, aber alle unter der Schwelle von {min_score} Basispunkten; {dropped} verworfen (Abfrage {query})",
        "ru": "Найдено кандидатов: {considered}, но все ниже порога {min_score} базисных пунктов; отброшено: {dropped} (запрос {query})",
        "pt": "{considered} candidatos encontrados, mas todos abaixo do limite de {min_score} pontos-base; {dropped} descartados (consulta {query})",
        "zh-TW": "有 {considered} 條候選，但均低於閾值 {min_score} 基點，已丟棄 {dropped} 條（查詢 {query}）",
    },
    "core.lesson_store.reason.appended": {
        "zh": "已追加 {subject} 的教训：第 {occurrences} 次，首次 {first_at}，本次 {last_at}",
        "en": "Appended a lesson for {subject}: occurrence {occurrences}, first {first_at}, latest {last_at}",
        "ja": "{subject} の教訓を追加しました。{occurrences} 回目、初回 {first_at}、今回 {last_at}",
        "ko": "{subject} 교훈을 추가했습니다. {occurrences}번째, 최초 {first_at}, 이번 {last_at}",
        "es": "Lección añadida para {subject}: aparición {occurrences}, primera {first_at}, última {last_at}",
        "fr": "Leçon ajoutée pour {subject} : occurrence {occurrences}, première {first_at}, dernière {last_at}",
        "de": "Lehre für {subject} hinzugefügt: Vorkommen {occurrences}, erstmals {first_at}, zuletzt {last_at}",
        "ru": "Урок для {subject} добавлен: случай {occurrences}, первый {first_at}, последний {last_at}",
        "pt": "Lição adicionada para {subject}: ocorrência {occurrences}, primeira {first_at}, última {last_at}",
        "zh-TW": "已追加 {subject} 的教訓：第 {occurrences} 次，首次 {first_at}，本次 {last_at}",
    },
    "core.lesson_store.error.bad_subject": {
        "zh": "subject 必须是非空字符串，得到 {value}",
        "en": "subject must be a non-empty string, got {value}",
        "ja": "subject は空でない文字列である必要があります（実際: {value}）",
        "ko": "subject는 비어 있지 않은 문자열이어야 합니다(실제: {value})",
        "es": "subject debe ser una cadena no vacía, se recibió {value}",
        "fr": "subject doit être une chaîne non vide, reçu {value}",
        "de": "subject muss eine nicht leere Zeichenkette sein, erhalten {value}",
        "ru": "subject должен быть непустой строкой, получено {value}",
        "pt": "subject deve ser uma string não vazia, recebido {value}",
        "zh-TW": "subject 必須是非空字串，得到 {value}",
    },
    "core.lesson_store.error.bad_symptom": {
        "zh": "symptom 必须是非空字符串，得到 {value}",
        "en": "symptom must be a non-empty string, got {value}",
        "ja": "symptom は空でない文字列である必要があります（実際: {value}）",
        "ko": "symptom은 비어 있지 않은 문자열이어야 합니다(실제: {value})",
        "es": "symptom debe ser una cadena no vacía, se recibió {value}",
        "fr": "symptom doit être une chaîne non vide, reçu {value}",
        "de": "symptom muss eine nicht leere Zeichenkette sein, erhalten {value}",
        "ru": "symptom должен быть непустой строкой, получено {value}",
        "pt": "symptom deve ser uma string não vazia, recebido {value}",
        "zh-TW": "symptom 必須是非空字串，得到 {value}",
    },
    "core.lesson_store.error.bad_cause": {
        "zh": "cause 必须是非空字符串，得到 {value}",
        "en": "cause must be a non-empty string, got {value}",
        "ja": "cause は空でない文字列である必要があります（実際: {value}）",
        "ko": "cause는 비어 있지 않은 문자열이어야 합니다(실제: {value})",
        "es": "cause debe ser una cadena no vacía, se recibió {value}",
        "fr": "cause doit être une chaîne non vide, reçu {value}",
        "de": "cause muss eine nicht leere Zeichenkette sein, erhalten {value}",
        "ru": "cause должен быть непустой строкой, получено {value}",
        "pt": "cause deve ser uma string não vazia, recebido {value}",
        "zh-TW": "cause 必須是非空字串，得到 {value}",
    },
    "core.lesson_store.error.bad_fix": {
        "zh": "fix 必须是非空字符串，得到 {value}",
        "en": "fix must be a non-empty string, got {value}",
        "ja": "fix は空でない文字列である必要があります（実際: {value}）",
        "ko": "fix는 비어 있지 않은 문자열이어야 합니다(실제: {value})",
        "es": "fix debe ser una cadena no vacía, se recibió {value}",
        "fr": "fix doit être une chaîne non vide, reçu {value}",
        "de": "fix muss eine nicht leere Zeichenkette sein, erhalten {value}",
        "ru": "fix должен быть непустой строкой, получено {value}",
        "pt": "fix deve ser uma string não vazia, recebido {value}",
        "zh-TW": "fix 必須是非空字串，得到 {value}",
    },
    "core.lesson_store.error.bad_evidence": {
        "zh": "evidence 必须是字符串元组（可为空），得到 {value}",
        "en": "evidence must be a tuple of strings (may be empty), got {value}",
        "ja": "evidence は文字列のタプル（空でも可）である必要があります（実際: {value}）",
        "ko": "evidence는 문자열 튜플(비어 있어도 됨)이어야 합니다(실제: {value})",
        "es": "evidence debe ser una tupla de cadenas (puede estar vacía), se recibió {value}",
        "fr": "evidence doit être un tuple de chaînes (éventuellement vide), reçu {value}",
        "de": "evidence muss ein Tupel von Zeichenketten sein (auch leer), erhalten {value}",
        "ru": "evidence должен быть кортежем строк (может быть пустым), получено {value}",
        "pt": "evidence deve ser uma tupla de strings (pode ser vazia), recebido {value}",
        "zh-TW": "evidence 必須是字串元組（可為空），得到 {value}",
    },
    "core.lesson_store.error.bad_tags": {
        "zh": "tags 必须是 frozenset 或 None（None 表示未声明），得到 {value}",
        "en": "tags must be a frozenset or None (None means undeclared), got {value}",
        "ja": "tags は frozenset または None（None は未宣言）である必要があります（実際: {value}）",
        "ko": "tags는 frozenset 또는 None(None은 미선언)이어야 합니다(실제: {value})",
        "es": "tags debe ser un frozenset o None (None significa no declarado), se recibió {value}",
        "fr": "tags doit être un frozenset ou None (None signifie non déclaré), reçu {value}",
        "de": "tags muss ein frozenset oder None sein (None bedeutet nicht deklariert), erhalten {value}",
        "ru": "tags должен быть frozenset или None (None означает не объявлено), получено {value}",
        "pt": "tags deve ser um frozenset ou None (None significa não declarado), recebido {value}",
        "zh-TW": "tags 必須是 frozenset 或 None（None 表示未宣告），得到 {value}",
    },
    "core.lesson_store.error.bad_at": {
        "zh": "at 必须是有限数值（int 或 float），得到 {value}",
        "en": "at must be a finite number (int or float), got {value}",
        "ja": "at は有限の数値（int または float）である必要があります（実際: {value}）",
        "ko": "at은 유한한 숫자(int 또는 float)여야 합니다(실제: {value})",
        "es": "at debe ser un número finito (int o float), se recibió {value}",
        "fr": "at doit être un nombre fini (int ou float), reçu {value}",
        "de": "at muss eine endliche Zahl (int oder float) sein, erhalten {value}",
        "ru": "at должно быть конечным числом (int или float), получено {value}",
        "pt": "at deve ser um número finito (int ou float), recebido {value}",
        "zh-TW": "at 必須是有限數值（int 或 float），得到 {value}",
    },
    "core.lesson_store.error.clock_backwards": {
        "zh": "时间回拨：本次 {at} 早于该 subject 上次的 {last_at}，拒绝追加",
        "en": "Clock moved backwards: {at} is earlier than this subject's last {last_at}; append refused",
        "ja": "時計の逆行：今回の {at} がこの subject の前回 {last_at} より前です。追加を拒否しました",
        "ko": "시계 역행: 이번 {at}이 해당 subject의 지난 {last_at}보다 이릅니다. 추가를 거부합니다",
        "es": "Reloj hacia atrás: {at} es anterior al último {last_at} de este subject; se rechaza la adición",
        "fr": "Horloge inversée : {at} est antérieur au dernier {last_at} de ce subject ; ajout refusé",
        "de": "Uhr läuft rückwärts: {at} liegt vor dem letzten {last_at} dieses subjects; Hinzufügen abgelehnt",
        "ru": "Часы идут назад: {at} раньше последнего {last_at} этого subject; добавление отклонено",
        "pt": "Relógio retrocedeu: {at} é anterior ao último {last_at} deste subject; adição recusada",
        "zh-TW": "時間回撥：本次 {at} 早於該 subject 上次的 {last_at}，拒絕追加",
    },
    "core.lesson_store.error.bad_min_score": {
        "zh": "min_score 必须是 0..10000 的整数且不能是布尔值，得到 {value}",
        "en": "min_score must be an integer in 0..10000 and not a bool, got {value}",
        "ja": "min_score は 0..10000 の整数で、真偽値は不可です（実際: {value}）",
        "ko": "min_score는 0..10000의 정수여야 하며 불리언은 허용되지 않습니다(실제: {value})",
        "es": "min_score debe ser un entero en 0..10000 y no un booleano, se recibió {value}",
        "fr": "min_score doit être un entier dans 0..10000 et non un booléen, reçu {value}",
        "de": "min_score muss eine ganze Zahl in 0..10000 und kein Boolescher Wert sein, erhalten {value}",
        "ru": "min_score должен быть целым числом в 0..10000, но не логическим, получено {value}",
        "pt": "min_score deve ser um inteiro em 0..10000 e não um booleano, recebido {value}",
        "zh-TW": "min_score 必須是 0..10000 的整數且不能是布林值，得到 {value}",
    },
}
