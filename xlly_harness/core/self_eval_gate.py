# -*- coding: utf-8 -*-
"""自改代码评估闸的判定层：三态结论、硬门槛优先、整数基点。

【职责边界】本模块只做「判定」。分维度加权评分的评分器在兄弟模块
``core/self_eval_gate_scorer.py``（``score`` / ``compare`` / ``should_merge``），
本文件末尾以显式再导出保留该 API。两层标尺不同（本模块是整数万分位，评分器
是浮点 ``0..100``），因此 ``SCORE_MIN`` / ``SCORE_MAX`` **不**跨层再导出，
避免同名不同义。

本文件距门禁的单文件硬上限（``tests/code_budget_test.py`` 的 1200 行）仍有
余量，但职责已闭合：新增能力优先落到兄弟模块或新的拆分模块，不要原地继续塞。
两层的读数**不可互换、禁止隐式换算**（完整口径见评分器 docstring）：万分位不是
百分比 ×100，``evaluate()`` 的三态也不折算成分数。

一句话契约
----------
「它改自己的代码前必须先过评估，分数不升就不合入。」

三态结论，只有一种能合入
------------------------
``PASS`` / ``REJECT`` / ``INSUFFICIENT_EVIDENCE``。第三种表示「基线或本轮
至少有一侧没跑全」：缺评估项、候选侧无读数、硬门槛没报全，都落在这里；它
**不是** ``PASS`` 的近义词——缺测等于没测，证明不了时只能取最保守方向。

硬门槛先判，分数不参与
----------------------
``regression_failures > 0``、``crashes > 0``、``security_hits > 0`` 只要
命中一条，结论就是 ``REJECT``，且报告里写明「被硬门槛拦下，与总分无关」。
总分字段仍会照常算出并原样保留，便于对照——但判定不读它。这样「分数再高」
也无法把一次回归失败、一次崩溃或一次安全规则命中洗掉。

「分数不升」的等号怎么处理（默认不合入）
------------------------------------
基线与候选**完全相等**时，默认行为是 **REJECT**：等分不代表有收益，自主改
自己的代码没有可测量的收益就不该合入；若放行等分，删测试、放宽口径这类
改动可以靠「恰好持平」混过去；代价还不对称——误拒只多一次人工评审，误放行
是把没有收益的改动写进自己。纯重构、纯删死代码这类全持平的改动应走人工
评审通道，显式传 ``allow_equal=True``。``None``（未传 = 用默认 = 不合入）/
``False``（显式拒绝等分）/ ``True``（显式放行等分）三态必须分开：``None``
与 ``False`` 行为一致，但 ``allow_equal_source`` 会区分 ``default`` /
``explicit_false`` / ``explicit_true``，避免把「没传」误读成「传了 False」。

必须给明细，不只给总分
----------------------
``GateDecision.deltas`` 逐项给出 ``baseline`` / ``candidate`` / ``delta`` /
``direction``（``up`` / ``down`` / ``same``）/ ``regressed``。总分上升但某项
下降时该项 ``direction == "down"``、``regressed is True``，并进 ``regressions``。

评估面可以钉住，也可以不钉
--------------------------
``evaluate`` 接受 ``expected_items``：给了，两侧读数的键集合都必须与它逐项
相等，否则 ``INSUFFICIENT_EVIDENCE`` + ``evidence_surface_mismatch``；不给，
则只比较交给它的两份读数——本模块**不定义**「应该评哪些项」。三个差集字段
各只表达一件事：

* ``missing``    = 期望有、且两侧都没有；
* ``asymmetric`` = 期望有、但只有一侧有（``b`` 候选缺、``c`` 基线缺都进这里）；
* ``extra``      = 至少一侧有、但不在期望里。

因此「两侧同时漏掉同一个关键项」在不钉评估面时是检测不到的：这不是实现
疏漏，而是职责边界（门禁不比它没收到的东西）。要封这个口，调用方必须传
``expected_items``，把评估面固定在基线那一刻。

``surface_pinned is True`` 只承诺两件事：调用方给了 ``expected_items``，且
两侧项集合与之逐项相等（三个差集全空）。它**不承诺**这份评估面本身是对的
——评估面选错（漏列了关键项）时该字段照样为真。一条状态词只承诺一件事。

分数一律整数
------------
评估项与总分都以**万分位基点**（``0..10000``）表示，权重也是整数。总分用
``divmod`` 拆商与余数，**不调用 ``round()``**、不做浮点运算；判定读精确的
加权和差值 ``delta_points``，显示用的 ``total_*`` 是商。

基线指纹
--------
``baseline_id`` 必填。缺失、空白或非字符串一律抛 ``GateConfigError``——
绝不「默认用空基线」继续比，那会把「没有基线」伪装成「基线全 0」。

国际化
------
本模块只产出 ``message_id`` + ``message_params``，不输出自然语言；10 个语种
（zh / en / ja / ko / es / fr / de / ru / pt / zh-TW）的词条以 ``I18N`` 随
模块交付，占位符跨语种一致。入口 ``translate(language, message_id, **params)``。

与既有模块的分工
----------------
``core/self_eval.py`` 是逐项否决的闸，``evals/gate.py`` 是真实流水线接口；
本模块只回答「两份读数怎么比、结论是什么」，不改动上述任何文件。
"""
from __future__ import annotations

from collections.abc import Mapping as MappingABC
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping, Optional

__all__ = [
    "ALLOW_EQUAL_DEFAULT",
    "ALLOW_EQUAL_FALSE",
    "ALLOW_EQUAL_TRUE",
    "DEFAULT_ALLOW_EQUAL",
    "DIRECTION_DOWN",
    "DIRECTION_SAME",
    "DIRECTION_UP",
    "FALLBACK_LANGUAGE",
    "GateConfigError",
    "GateDecision",
    "I18N",
    "INSUFFICIENT_EVIDENCE",
    "ItemDelta",
    "MANDATORY_HARD_GATES",
    "MESSAGE_IDS",
    "PASS",
    "REJECT",
    "SCORE_MAX",
    "SCORE_MIN",
    "SUPPORTED_LANGUAGES",
    "evaluate",
    "translate",
]

#: 三态结论。只有 ``PASS`` 允许合入；另外两个都必须当作「不放行」。
PASS = "PASS"
REJECT = "REJECT"
INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
OUTCOMES = (PASS, REJECT, INSUFFICIENT_EVIDENCE)

#: 必须上报的三条硬门槛。缺报任何一条 = 证明不了「干净」= 证据不足。
MANDATORY_HARD_GATES = ("regression_failures", "crashes", "security_hits")

#: 等分的默认行为：**不合入**（理由见模块 docstring）。
DEFAULT_ALLOW_EQUAL = False

#: ``allow_equal`` 的来源标记：三态必须可区分，不能把 None 记成 False。
ALLOW_EQUAL_DEFAULT = "default"
ALLOW_EQUAL_FALSE = "explicit_false"
ALLOW_EQUAL_TRUE = "explicit_true"

#: 单项分数的整数标尺：万分位基点。
SCORE_MIN = 0
SCORE_MAX = 10000

#: 逐项方向。
DIRECTION_UP = "up"
DIRECTION_DOWN = "down"
DIRECTION_SAME = "same"

#: 机器可读原因码（与国际化 message_id 分离，便于日志聚合）。
REASON_HARD_GATE = "hard_gate_failed"
REASON_HARD_GATE_UNREPORTED = "hard_gate_unreported"
REASON_IMPROVED = "score_improved"
REASON_EQUAL_REJECTED = "score_equal_rejected"
REASON_EQUAL_ALLOWED = "score_equal_allowed"
REASON_DECREASED = "score_decreased"
REASON_INCOMPLETE = "evidence_incomplete"
REASON_SURFACE_MISMATCH = "evidence_surface_mismatch"
REASON_CANDIDATE_MISSING = "candidate_missing"
REASON_EMPTY = "evidence_empty"

#: 词条块与 message_id 常量已搬到纯数据兄弟模块（单向依赖，见其 docstring）。
#: 这里显式再导出，保证 ``I18N`` / ``MESSAGE_IDS`` / ``SUPPORTED_LANGUAGES`` /
#: ``FALLBACK_LANGUAGE`` / 全部 ``MSG_*`` 在 ``self_eval_gate`` 命名空间原样可达。
from .self_eval_gate_i18n import (  # noqa: F401
    FALLBACK_LANGUAGE,
    I18N,
    MESSAGE_IDS,
    MSG_CANDIDATE_MISSING,
    MSG_DECREASED,
    MSG_EMPTY,
    MSG_EQUAL_ALLOWED,
    MSG_EQUAL_REJECTED,
    MSG_HARD_GATE,
    MSG_HARD_GATE_UNREPORTED,
    MSG_IMPROVED,
    MSG_INCOMPLETE,
    MSG_SURFACE_MISMATCH,
    SUPPORTED_LANGUAGES,
)


class GateConfigError(ValueError):
    """调用方配置错误（不是判定结果，必须让调用方看见）。

    ``code`` 是机器可读的原因码，便于上层把它翻成提示；``payload`` 保留
    原始读数，避免错误信息只剩一句话、无法复核。
    """

    def __init__(self, message: str, *, code: str = "invalid_config",
                 payload: Optional[dict] = None):
        self.code = str(code or "invalid_config")
        self.payload = dict(payload or {})
        super().__init__(message)


@dataclass(frozen=True)
class ItemDelta:
    """单个评估项的前后对照。

    ``delta`` 是整数基点差；``direction`` 为 ``up`` / ``down`` / ``same``；
    ``regressed`` 是 ``direction == "down"`` 的显式别名——调用方不该靠
    字符串比较来判断「有没有退步」。
    """

    item: str
    baseline: int
    candidate: int
    delta: int
    direction: str
    regressed: bool

    def as_dict(self) -> dict:
        return {
            "item": self.item,
            "baseline": self.baseline,
            "candidate": self.candidate,
            "delta": self.delta,
            "direction": self.direction,
            "regressed": self.regressed,
        }


@dataclass(frozen=True)
class GateDecision:
    """判定报告：``outcome`` 是结论，其余字段回答「为什么」。"""

    outcome: str
    baseline_id: str
    reason: str
    message_id: str
    message_params: Mapping = field(default_factory=dict)
    weight_total: int = 0
    total_baseline: Optional[int] = None
    total_candidate: Optional[int] = None
    total_delta: Optional[int] = None
    baseline_remainder: Optional[int] = None
    candidate_remainder: Optional[int] = None
    delta_points: Optional[int] = None
    deltas: tuple = ()
    regressions: tuple = ()
    missing_items: tuple = ()
    missing_baseline: tuple = ()
    missing_candidate: tuple = ()
    hard_gate_failures: tuple = ()
    unreported_hard_gates: tuple = ()
    #: 评估面是否被调用方钉住且两侧逐项相符——只承诺「钉住了、对上了」，
    #: **不承诺**「这份评估面本身是正确的」。两者是不同的问题，不能合并。
    surface_pinned: bool = False
    #: 评估面三个互不重叠的差集，定义见模块 docstring「评估面可以钉住」一节。
    missing: tuple = ()
    asymmetric: tuple = ()
    extra: tuple = ()
    allow_equal: bool = False
    allow_equal_source: str = ALLOW_EQUAL_DEFAULT

    @property
    def merged(self) -> bool:
        """是否允许合入。只有 ``PASS`` 为真；证据不足绝不算通过。"""
        return self.outcome == PASS

    def as_dict(self) -> dict:
        """JSON 安全的结构化视图（落日志 / 事后复核用）。"""
        return {
            "outcome": self.outcome,
            "merged": self.merged,
            "baseline_id": self.baseline_id,
            "reason": self.reason,
            "message_id": self.message_id,
            "message_params": dict(self.message_params),
            "weight_total": self.weight_total,
            "total_baseline": self.total_baseline,
            "total_candidate": self.total_candidate,
            "total_delta": self.total_delta,
            "baseline_remainder": self.baseline_remainder,
            "candidate_remainder": self.candidate_remainder,
            "delta_points": self.delta_points,
            "deltas": [item.as_dict() for item in self.deltas],
            "regressions": list(self.regressions),
            "missing_items": list(self.missing_items),
            "missing_baseline": list(self.missing_baseline),
            "missing_candidate": list(self.missing_candidate),
            "hard_gate_failures": [list(pair) for pair in self.hard_gate_failures],
            "unreported_hard_gates": list(self.unreported_hard_gates),
            "surface_pinned": self.surface_pinned,
            "missing": list(self.missing),
            "asymmetric": list(self.asymmetric),
            "extra": list(self.extra),
            "allow_equal": self.allow_equal,
            "allow_equal_source": self.allow_equal_source,
        }


def _is_int(value: Any) -> bool:
    """``bool`` 是 ``int`` 子类，必须显式排除，否则 True 会被当成 1 分。"""
    return isinstance(value, int) and not isinstance(value, bool)


def _require_int(value: Any, *, field_name: str, code: str,
                 minimum: int = 0,
                 maximum: Optional[int] = None) -> int:
    """整数校验：不做任何隐式转换（``"88"``、``88.0`` 都算错）。"""
    if not _is_int(value):
        raise GateConfigError(
            "%s must be an integer, got %r" % (field_name, value),
            code=code,
            payload={"field": field_name, "value": repr(value)})
    if value < minimum:
        raise GateConfigError(
            "%s must be >= %d, got %r" % (field_name, minimum, value),
            code=code,
            payload={"field": field_name, "value": value})
    if maximum is not None and value > maximum:
        raise GateConfigError(
            "%s must be <= %d, got %r" % (field_name, maximum, value),
            code=code,
            payload={"field": field_name, "value": value})
    return value


def _normalize_baseline_id(raw: Any) -> str:
    """基线指纹必填；缺失不许「默认用空基线」。"""
    if not isinstance(raw, str) or not raw.strip():
        raise GateConfigError(
            "baseline_id must be a non-empty string, got %r" % (raw,),
            code="baseline_id_missing",
            payload={"value": repr(raw)})
    return raw.strip()


def _normalize_allow_equal(raw: Any) -> tuple:
    """``None`` / ``False`` / ``True`` 三态分开；其它值一律配置错误。"""
    if raw is None:
        return DEFAULT_ALLOW_EQUAL, ALLOW_EQUAL_DEFAULT
    if isinstance(raw, bool):
        return raw, (ALLOW_EQUAL_TRUE if raw else ALLOW_EQUAL_FALSE)
    raise GateConfigError(
        "allow_equal must be None, False or True, got %r" % (raw,),
        code="invalid_allow_equal",
        payload={"value": repr(raw)})


def _normalize_expected_items(raw: Any) -> Optional[tuple]:
    """评估面白名单：``None`` 表示不钉；给了就必须是去重的非空字符串序列。

    字符串本身是序列，必须显式拒绝——否则 ``"correctness"`` 会被当成十个
    单字母评估项，静默通过。
    """
    if raw is None:
        return None
    if isinstance(raw, str):
        raise GateConfigError(
            "expected_items must be a sequence of item names, not a string: %r"
            % (raw,),
            code="invalid_expected_items",
            payload={"value": repr(raw)})
    if not isinstance(raw, (list, tuple, set, frozenset)):
        raise GateConfigError(
            "expected_items must be a sequence, got %s"
            % type(raw).__name__,
            code="invalid_expected_items",
            payload={"type": type(raw).__name__})
    names = []
    for name in raw:
        if not isinstance(name, str) or not name:
            raise GateConfigError(
                "expected_items entry must be a non-empty string, got %r"
                % (name,),
                code="invalid_expected_items",
                payload={"value": repr(name)})
        names.append(name)
    if len(set(names)) != len(names):
        raise GateConfigError(
            "expected_items contains duplicates: %r" % (sorted(names),),
            code="invalid_expected_items",
            payload={"items": sorted(names)})
    return tuple(sorted(names))


def _surface_diff(expected: tuple, baseline: Mapping,
                  candidate: Mapping) -> tuple:
    """按 ``expected`` 求三个互不重叠的差集：(缺项, 单侧项, 多项)。

    ``missing`` 只装两侧都没有的项，只有一侧有的进 ``asymmetric``。
    """
    expected_set = set(expected)
    baseline_keys = set(baseline)
    candidate_keys = set(candidate)
    missing = tuple(sorted(expected_set - baseline_keys - candidate_keys))
    asymmetric = tuple(sorted(
        (expected_set & baseline_keys) ^ (expected_set & candidate_keys)))
    extra = tuple(sorted((baseline_keys | candidate_keys) - expected_set))
    return missing, asymmetric, extra


def _normalize_side(raw: Any, *, label: str, required: bool) -> Optional[dict]:
    """把 ``{item: 整数基点}`` 归一成普通 dict；非法读数立即报错。"""
    if raw is None:
        if required:
            raise GateConfigError(
                "%s readings are required" % label,
                code="baseline_missing" if label == "baseline"
                else "candidate_missing",
                payload={"side": label})
        return None
    if not isinstance(raw, MappingABC):
        raise GateConfigError(
            "%s readings must be a mapping, got %s"
            % (label, type(raw).__name__),
            code="invalid_side",
            payload={"side": label, "type": type(raw).__name__})
    out = {}
    for name, value in raw.items():
        if not isinstance(name, str) or not name:
            raise GateConfigError(
                "%s item name must be a non-empty string, got %r"
                % (label, name),
                code="invalid_item_name",
                payload={"side": label, "value": repr(name)})
        out[name] = _require_int(
            value, field_name="%s.%s" % (label, name),
            code="invalid_item_score", minimum=SCORE_MIN,
            maximum=SCORE_MAX)
    return out


def _normalize_weights(raw: Any, items: tuple) -> Mapping:
    """权重缺省为全 1；显式传入时必须与评估项集合严格一致。"""
    if raw is None:
        return MappingProxyType({name: 1 for name in items})
    if not isinstance(raw, MappingABC):
        raise GateConfigError(
            "weights must be a mapping, got %s" % type(raw).__name__,
            code="invalid_weights",
            payload={"type": type(raw).__name__})
    expected = set(items)
    if set(raw) != expected:
        raise GateConfigError(
            "weights keys must match items exactly: expected=%r got=%r"
            % (sorted(expected), sorted(str(name) for name in raw)),
            code="invalid_weights",
            payload={"expected": sorted(expected)})
    out = {}
    for name in items:
        out[name] = _require_int(
            raw[name], field_name="weights.%s" % name,
            code="invalid_weights")
    if sum(out.values()) <= 0:
        raise GateConfigError(
            "weights sum must be > 0",
            code="invalid_weights",
            payload={"weights": dict(out)})
    return MappingProxyType(out)


def _hard_gate_report(raw: Any) -> tuple:
    """返回 ``(失败门槛, 未上报门槛)``；值 > 0 才算命中。"""
    if raw is None:
        return (), tuple(MANDATORY_HARD_GATES)
    if not isinstance(raw, MappingABC):
        raise GateConfigError(
            "hard_gates must be a mapping, got %s" % type(raw).__name__,
            code="invalid_hard_gates",
            payload={"type": type(raw).__name__})
    failures = []
    for name in raw:
        if not isinstance(name, str) or not name:
            raise GateConfigError(
                "hard gate name must be a non-empty string, got %r" % (name,),
                code="invalid_hard_gates",
                payload={"value": repr(name)})
        value = raw[name]
        if isinstance(value, bool):
            count = int(value)
        elif _is_int(value):
            count = value
        else:
            raise GateConfigError(
                "hard gate %r value must be int or bool, got %r"
                % (name, value),
                code="invalid_hard_gate",
                payload={"gate": name, "value": repr(value)})
        if count < 0:
            raise GateConfigError(
                "hard gate %r value must be >= 0, got %r" % (name, count),
                code="invalid_hard_gate",
                payload={"gate": name, "value": count})
        if count > 0:
            failures.append((name, count))
    failures.sort(key=lambda pair: pair[0])
    unreported = tuple(
        name for name in MANDATORY_HARD_GATES if name not in raw)
    return tuple(failures), unreported


def _build_deltas(baseline: Mapping, candidate: Mapping) -> tuple:
    """逐项差值（按项名排序，保证输出确定）。"""
    out = []
    for name in sorted(baseline):
        before = baseline[name]
        after = candidate[name]
        delta = after - before
        if delta > 0:
            direction = DIRECTION_UP
        elif delta < 0:
            direction = DIRECTION_DOWN
        else:
            direction = DIRECTION_SAME
        out.append(ItemDelta(
            item=name,
            baseline=before,
            candidate=after,
            delta=delta,
            direction=direction,
            regressed=direction == DIRECTION_DOWN,
        ))
    return tuple(out)


def _fmt_total(value: Optional[int]) -> str:
    return "-" if value is None else str(value)


def _fmt_signed(value: Optional[int]) -> str:
    if value is None:
        return "-"
    return ("+%d" % value) if value > 0 else str(value)


def _fmt_names(names: tuple) -> str:
    return ", ".join(names) if names else "-"


def _fmt_gates(failures: tuple) -> str:
    if not failures:
        return "-"
    return ", ".join("%s=%d" % (name, count) for name, count in failures)


def _build_message(reason: str, *, total_baseline: Optional[int],
                   total_candidate: Optional[int],
                   delta_points: Optional[int], regressions: tuple,
                   missing_items: tuple, gate_failures: tuple,
                   gate_unreported: tuple,
                   surface_missing: tuple = (),
                   surface_extra: tuple = ()) -> tuple:
    """原因码 -> (message_id, 渲染参数)。参数始终补齐模板占位符。"""
    if reason == REASON_HARD_GATE:
        return MSG_HARD_GATE, {
            "gates": _fmt_gates(gate_failures),
            "baseline": _fmt_total(total_baseline),
            "candidate": _fmt_total(total_candidate),
        }
    if reason == REASON_HARD_GATE_UNREPORTED:
        return MSG_HARD_GATE_UNREPORTED, {
            "gates": _fmt_names(gate_unreported),
        }
    if reason == REASON_INCOMPLETE:
        return MSG_INCOMPLETE, {"missing": _fmt_names(missing_items)}
    if reason == REASON_SURFACE_MISMATCH:
        return MSG_SURFACE_MISMATCH, {
            "missing": _fmt_names(surface_missing),
            "extra": _fmt_names(surface_extra),
        }
    if reason == REASON_CANDIDATE_MISSING:
        return MSG_CANDIDATE_MISSING, {}
    if reason == REASON_EMPTY:
        return MSG_EMPTY, {}
    base = {
        "baseline": _fmt_total(total_baseline),
        "candidate": _fmt_total(total_candidate),
    }
    if reason == REASON_IMPROVED:
        return MSG_IMPROVED, dict(
            base, delta=_fmt_signed(delta_points),
            regressions=_fmt_names(regressions))
    if reason == REASON_EQUAL_ALLOWED:
        return MSG_EQUAL_ALLOWED, dict(
            base, regressions=_fmt_names(regressions))
    if reason == REASON_EQUAL_REJECTED:
        return MSG_EQUAL_REJECTED, dict(
            base, regressions=_fmt_names(regressions))
    if reason == REASON_DECREASED:
        return MSG_DECREASED, dict(
            base, delta=_fmt_signed(delta_points),
            regressions=_fmt_names(regressions))
    raise GateConfigError(
        "unknown decision reason: %r" % (reason,), code="unknown_reason")


def _template(language: Any, message_id: str) -> str:
    """取模板：未知语言显式降级到 en；未知 message_id 视为编程错误。"""
    table = I18N[FALLBACK_LANGUAGE]
    if message_id not in table:
        raise GateConfigError(
            "unknown message id: %r" % (message_id,),
            code="unknown_message_id",
            payload={"message_id": message_id})
    if isinstance(language, str):
        found = I18N.get(language.strip())
        if found is not None:
            return found[message_id]
    return table[message_id]


def translate(language: Any, message_id: str, **params: Any) -> str:
    """渲染词条。

    第一个形参是 ``language``（不是 ``key``）：语言在前、消息在后，与
    ``gettext`` 的习惯相反是有意的——这里必须先把语言确定下来，再查词条，
    避免调用方把两者写反却静默拿到默认语种。

    未知语言降级到 ``en``；未知 ``message_id`` 抛 ``GateConfigError``；
    占位符缺失同样抛错（不返回带 ``{}`` 的残句）。
    """
    template = _template(language, message_id)
    try:
        return template.format(**params)
    except (KeyError, IndexError) as exc:
        raise GateConfigError(
            "message %r missing placeholder: %r" % (message_id, exc),
            code="missing_placeholder",
            payload={"message_id": message_id}) from exc


def _score_sides(baseline_scores: Mapping,
                 candidate_scores: Optional[Mapping],
                 weights: Any, missing_items: tuple,
                 surface_mismatch: bool = False) -> tuple:
    """算精确加权和与显示用的商；证据不完整时整组返回空值。

    返回 ``(weight_total, total_baseline, total_candidate, total_delta,
    baseline_remainder, candidate_remainder, delta_points, deltas)``。

    评估面不符时同样不评分：在一份「不在约定面上」的读数上算出来的总分
    没有对照意义，留给日志的反而是一个容易被误读的数。
    """
    if (not baseline_scores or candidate_scores is None or missing_items
            or surface_mismatch):
        return (0, None, None, None, None, None, None, ())
    resolved = _normalize_weights(weights, tuple(sorted(baseline_scores)))
    weighted_baseline = sum(
        baseline_scores[name] * resolved[name] for name in resolved)
    weighted_candidate = sum(
        candidate_scores[name] * resolved[name] for name in resolved)
    weight_total = sum(resolved.values())
    total_baseline, baseline_remainder = divmod(
        weighted_baseline, weight_total)
    total_candidate, candidate_remainder = divmod(
        weighted_candidate, weight_total)
    return (
        weight_total,
        total_baseline,
        total_candidate,
        total_candidate - total_baseline,
        baseline_remainder,
        candidate_remainder,
        weighted_candidate - weighted_baseline,
        _build_deltas(baseline_scores, candidate_scores),
    )


def _verdict(*, gate_failures: tuple, gate_unreported: tuple,
             candidate_scores: Optional[Mapping], missing_items: tuple,
             baseline_scores: Mapping, delta_points: Optional[int],
             equal_allowed: bool, surface_mismatch: bool = False) -> tuple:
    """判定优先级（写死）：硬门槛 > 证据完整性 > 分数比较。"""
    if gate_failures:
        return REJECT, REASON_HARD_GATE
    if gate_unreported:
        return INSUFFICIENT_EVIDENCE, REASON_HARD_GATE_UNREPORTED
    if candidate_scores is None:
        return INSUFFICIENT_EVIDENCE, REASON_CANDIDATE_MISSING
    if surface_mismatch:
        return INSUFFICIENT_EVIDENCE, REASON_SURFACE_MISMATCH
    if missing_items:
        return INSUFFICIENT_EVIDENCE, REASON_INCOMPLETE
    if not baseline_scores:
        return INSUFFICIENT_EVIDENCE, REASON_EMPTY
    if delta_points > 0:
        return PASS, REASON_IMPROVED
    if delta_points == 0:
        if equal_allowed:
            return PASS, REASON_EQUAL_ALLOWED
        return REJECT, REASON_EQUAL_REJECTED
    return REJECT, REASON_DECREASED


def evaluate(baseline: Any, candidate: Any, *, baseline_id: Any,
             hard_gates: Any = None, weights: Any = None,
             expected_items: Any = None,
             allow_equal: Any = None) -> GateDecision:
    """比较改前/改后两份读数，返回三态判定报告。

    参数
    ----
    baseline: 基线读数 ``{评估项: 整数基点}``；必填，``None`` 是配置错误。
    candidate: 候选读数；``None`` 表示本轮没跑 -> ``INSUFFICIENT_EVIDENCE``。
    baseline_id: 基线指纹；必填，缺失/空白 -> ``GateConfigError``。
    hard_gates: ``{门槛名: 次数}``，值 > 0 即命中；缺 ``MANDATORY_HARD_GATES``
        中任一条 -> ``INSUFFICIENT_EVIDENCE``（证明不了干净）。
    weights: 整数权重；缺省全 1，显式传入时必须与评估项集合一致且和 > 0。
    expected_items: 评估面白名单（评估项键名序列）。给了，两侧读数的键集合
        都必须与它逐项相等，否则 ``INSUFFICIENT_EVIDENCE`` +
        ``evidence_surface_mismatch``，并在 ``decision.missing`` /
        ``decision.extra`` 报出差集；不给，则只比较交给它的两份读数——
        本模块不定义「应该评哪些项」。与 ``weights`` 同时给时，两者键集合
        必须一致，否则 ``GateConfigError``（不互相覆盖、不取交集、不静默
        以某一个为准）。
    allow_equal: ``None`` 用默认（**不合入**，理由见模块 docstring）；
        ``False`` 显式拒绝等分；``True`` 显式放行等分。三者报告可区分。

    ``surface_pinned`` 的承诺边界
    ----------------------------
    为 ``True`` 只说明两件事：调用方给了 ``expected_items``，且两侧项集合
    与之逐项相等。它**不承诺**这份评估面本身是对的——评估面选错（漏列了
    关键项）时该字段照样为真。一条状态词只承诺一件事，避免调用方把
    「钉住了」读成「评对了」。

    判定优先级（写死）
    ------------------
    1. 硬门槛命中 -> ``REJECT``（与总分无关，总分字段照常保留）；
    2. 硬门槛没报全 / 候选侧无读数 / 评估面不符 / 缺评估项 / 评估项为空 ->
       ``INSUFFICIENT_EVIDENCE``；
    3. 精确加权和上升 -> ``PASS``；持平 -> 按 ``allow_equal``；下降 -> ``REJECT``。

    输入非法（非整数、越界、权重不匹配等）抛 ``GateConfigError``：这是调用
    方的错误，不是「闸门判了拒绝」，不能混入三态结论里。
    """
    baseline_key = _normalize_baseline_id(baseline_id)
    equal_allowed, equal_source = _normalize_allow_equal(allow_equal)
    expected = _normalize_expected_items(expected_items)
    _check_weights_surface(weights, expected)
    baseline_scores = _normalize_side(baseline, label="baseline", required=True)
    candidate_scores = _normalize_side(
        candidate, label="candidate", required=False)
    gate_failures, gate_unreported = _hard_gate_report(hard_gates)
    return _decide(
        baseline_key=baseline_key,
        baseline_scores=baseline_scores,
        candidate_scores=candidate_scores,
        gate_failures=gate_failures,
        gate_unreported=gate_unreported,
        weights=weights,
        expected=expected,
        equal_allowed=equal_allowed,
        equal_source=equal_source,
    )


def _check_weights_surface(weights: Any, expected: Optional[tuple]) -> None:
    """``weights`` 与 ``expected_items`` 同时给时，键集合必须一致。

    不互相覆盖、不取交集、不静默以某一个为准：两种「评估面声明」打架时，
    任何自动裁决都是替调用方猜意图，而猜错的后果是评估面悄悄变窄。
    """
    if expected is None or not isinstance(weights, MappingABC):
        return
    if set(weights) == set(expected):
        return
    raise GateConfigError(
        "weights keys must match expected_items exactly: expected=%r got=%r"
        % (sorted(expected), sorted(str(name) for name in weights)),
        code="weights_surface_mismatch",
        payload={"expected": sorted(expected)})


def _decide(*, baseline_key: str, baseline_scores: Mapping,
            candidate_scores: Optional[Mapping], gate_failures: tuple,
            gate_unreported: tuple, weights: Any,
            expected: Optional[tuple], equal_allowed: bool,
            equal_source: str) -> GateDecision:
    """校验通过之后的纯判定：证据面 -> 评分 -> 判定 -> 报告。"""
    if candidate_scores is None:
        missing_baseline = ()
        missing_candidate = ()
    else:
        missing_baseline = tuple(
            sorted(set(candidate_scores) - set(baseline_scores)))
        missing_candidate = tuple(
            sorted(set(baseline_scores) - set(candidate_scores)))
    missing_items = tuple(
        sorted(set(missing_baseline) | set(missing_candidate)))

    surface_missing = surface_asymmetric = surface_extra = ()
    if expected is not None and candidate_scores is not None:
        (surface_missing, surface_asymmetric,
         surface_extra) = _surface_diff(
            expected, baseline_scores, candidate_scores)
    surface_mismatch = bool(
        surface_missing or surface_asymmetric or surface_extra)
    surface_pinned = (expected is not None and candidate_scores is not None
                      and not surface_mismatch)

    # 比例拆分一律用 divmod：商给显示，余数留给复核；判定读精确加权和。
    (weight_total, total_baseline, total_candidate, total_delta,
     baseline_remainder, candidate_remainder, delta_points,
     deltas) = _score_sides(
        baseline_scores, candidate_scores, weights, missing_items,
        surface_mismatch)

    outcome, reason = _verdict(
        gate_failures=gate_failures,
        gate_unreported=gate_unreported,
        candidate_scores=candidate_scores,
        missing_items=missing_items,
        baseline_scores=baseline_scores,
        delta_points=delta_points,
        equal_allowed=equal_allowed,
        surface_mismatch=surface_mismatch,
    )

    regressions = tuple(
        item.item for item in deltas if item.regressed)
    message_id, params = _build_message(
        reason,
        total_baseline=total_baseline,
        total_candidate=total_candidate,
        delta_points=delta_points,
        regressions=regressions,
        missing_items=missing_items,
        gate_failures=gate_failures,
        gate_unreported=gate_unreported,
        surface_missing=surface_missing + surface_asymmetric,
        surface_extra=surface_extra,
    )
    return GateDecision(
        outcome=outcome,
        baseline_id=baseline_key,
        reason=reason,
        message_id=message_id,
        message_params=MappingProxyType(params),
        weight_total=weight_total,
        total_baseline=total_baseline,
        total_candidate=total_candidate,
        total_delta=total_delta,
        baseline_remainder=baseline_remainder,
        candidate_remainder=candidate_remainder,
        delta_points=delta_points,
        deltas=deltas,
        regressions=regressions,
        missing_items=missing_items,
        missing_baseline=missing_baseline,
        missing_candidate=missing_candidate,
        hard_gate_failures=gate_failures,
        unreported_hard_gates=gate_unreported,
        surface_pinned=surface_pinned,
        missing=surface_missing,
        asymmetric=surface_asymmetric,
        extra=surface_extra,
        allow_equal=equal_allowed,
        allow_equal_source=equal_source,
    )


# ── 评分器 API 再导出（判据 4：以重构为名删能力） ──────────────────────
# 13 个名字来自兄弟模块，行为与标尺全在那边；这里只做**同名同义**转发。
# ``SCORE_MIN`` / ``SCORE_MAX`` 故意不导出：本模块是整数万分位，评分器是
# 浮点 0..100，同名不同义，导出等于制造第二种解释。
from .self_eval_gate_scorer import (  # noqa: E402
    DEFAULT_WEIGHTS as DEFAULT_WEIGHTS,
    DIMENSIONS as DIMENSIONS,
    DIMENSION_LABEL_KEYS as DIMENSION_LABEL_KEYS,
    EVIDENCE_MISSING_KEY as EVIDENCE_MISSING_KEY,
    MASKED_REGRESSION_KEY as MASKED_REGRESSION_KEY,
    REASON_DECREASED as REASON_DECREASED,
    REASON_INVALID as REASON_INVALID,
    REASON_MERGED as REASON_MERGED,
    REASON_MESSAGE_KEYS as REASON_MESSAGE_KEYS,
    REASON_MISSING as REASON_MISSING,
    REASON_TIED as REASON_TIED,
    REASON_WEIGHTS as REASON_WEIGHTS,
    TIE_POLICY as TIE_POLICY,
    TIED_ALLOWED_MESSAGE_KEY as TIED_ALLOWED_MESSAGE_KEY,
)
from .self_eval_gate_scorer import (  # noqa: E402
    DimensionDelta as DimensionDelta,
    GateInputError as GateInputError,
    MergeDecision as MergeDecision,
    compare as compare,
    score as score,
    should_merge as should_merge,
)
