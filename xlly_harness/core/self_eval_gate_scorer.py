# -*- coding: utf-8 -*-
"""自改代码评估闸的评分器（2026-11-10）：分维度打分，**严格上升**才允许合入。

与 ``core/self_eval_gate.py`` 的分工（两套标尺，禁止互相换算）
------------------------------------------------------------
本模块是**分项评分器**：输入四维分数（浮点 ``0..100``）与证据项，输出
``MergeDecision``（总分、逐维增减、``masked_regressions``、``review_required``）。
兄弟模块 ``core/self_eval_gate.py`` 是**发布门禁判定层**：输入任意评估项的
整数基点（``0..10000``），输出三态 ``PASS`` / ``REJECT`` / ``INSUFFICIENT_EVIDENCE``。

两者读数**不可互换、不得隐式换算**：万分位不是「百分比 ×100」，四维也不是
判定层的评估项集合；本模块不读判定层的常量，判定层也不把 ``evaluate()`` 的
三态折算成分数。要跨层，只能由调用方显式选择用哪一套，并把选择写进调用点。
依赖方向单向：``self_eval_gate`` 末尾再导出本模块，本模块**不**在顶层 import 它
（需要时在函数体内按需取）。

与 ``core/self_eval.py`` 的分工
------------------------------
``self_eval.py`` 是**逐项否决**的闸，它拒绝任何加权，因为加权会把
「通过率 +2、代码规模 -5」互相抵消。本模块回答的是另一半问题：当上游
已经给出四个维度的分数时，如何把它变成**可复现**的判定。两者并不冲突：
本模块把「总分涨了、某项却掉了」显式暴露为 ``masked_regressions`` 并要求
``review_required=True``，而不是让抵消悄悄发生。

三条被钉死的不变量
------------------
1. **确定性**：同一输入两次运行必得同一分。模块不读时钟、不用随机数、
   不读环境变量；维度一律按 ``DIMENSIONS`` 的固定顺序累加（``math.fsum``），
   总分统一四舍五入到 ``SCORE_DECIMALS`` 位小数后再比较。输入映射的键
   顺序、证据项顺序之外的任何差异都不会改变读数。
2. **失败即闭合**：缺维度、非数值（含 ``bool``、``"95"`` 这类字符串、
   ``NaN/inf``）、超出 ``[0, 100]``、权重非法 —— 一律判「不合入」，并把
   原因码与原始值写进报告。绝不把缺失读数当成 0 分或满分。
3. **结论可复核**：``MergeDecision`` 不只给总分，还给每个被扣分维度的
   前后读数、加权影响与该维度**原样带入**的证据项。

持平怎么办（明确建议：默认不合入）
--------------------------------
用户给的规则是「分数不升不合入」。字面上「不升」包含持平，因此默认
``allow_tie=False`` —— **持平不放行**。理由：

* 持平意味着这次改动没有产出任何可测量的收益；自主改代码的闸门在
  「没有证据」时应当取最保守方向，而不是把「没变坏」当成「值得合入」；
* 若放开持平，删测试、放宽口径这类改动就能靠「恰好持平」通过；
* 与被拒相比，误放行的代价不对称：被拒只是多一次人工评审，误放行是把
  一次没有收益的改动写进自己。

代价与出口：纯重构、纯删死代码、纯文档改动通常**四个维度全部持平**，会被
本闸挡住。这类改动不该走自主合入通道，而应走人工评审通道 —— 显式传
``allow_tie=True``，同时报告里 ``tie=True`` 与 ``review_required=True``
仍然保留，避免把「人工放行的持平」误读成「分数提升了」。

权重依据
--------
``DEFAULT_WEIGHTS`` 刻意不取等权，理由写在常量注释里：闸门服务的是
「自主改自己的代码」，静默改坏行为的风险远高于变慢。

用户可见文本
------------
本模块**不拼**任何用户可见文案，只产出 ``message_key`` /
``message_params`` 与被扣分维度的机器可读证据。词条走本地 ``I18N_TERMS``
（10 语种），导入时按 ``routes_tools_v2`` 同一条 ``setdefault`` 路径补进
``i18n._MESSAGES``：只补缺、不覆盖既有官方译文；``i18n_registry`` 的
``LOCAL_CATALOGS`` 同步登记，避免 ⑤ 把「已译但不在语种文件里」判成未定义。
"""
from __future__ import annotations

import math
from collections.abc import Mapping as MappingABC
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping, Optional

__all__ = [
    "DEFAULT_WEIGHTS",
    "DIMENSIONS",
    "DIMENSION_LABEL_KEYS",
    "EVIDENCE_MISSING_KEY",
    "GateInputError",
    "I18N_TERMS",
    "MASKED_REGRESSION_KEY",
    "MergeDecision",
    "DimensionDelta",
    "REASON_DECREASED",
    "REASON_INVALID",
    "REASON_MERGED",
    "REASON_MESSAGE_KEYS",
    "REASON_MISSING",
    "REASON_TIED",
    "REASON_WEIGHTS",
    "SCORE_MAX",
    "SCORE_MIN",
    "TIE_POLICY",
    "TIED_ALLOWED_MESSAGE_KEY",
    "compare",
    "score",
    "should_merge",
]

#: 评分维度，同时也是**累加顺序**（顺序固定 = 浮点结果可复现）。
DIMENSIONS = ("correctness", "regression", "maintainability", "performance")

#: 默认权重，和为 1.0。依据（不是拍脑袋的等权）：
#:   · correctness 0.45 —— 闸门拦的是「自己改自己的代码」。把正确的改成错误的，
#:     用户直接受损，且事后最难发现，权重必须最高；
#:   · regression  0.30 —— 破坏既有行为是第二优先：功能「没变差」比「变得更好」
#:     更基础，但它可由测试套件部分兜住，故略低于正确性；
#:   · maintainability 0.15 —— 影响的是下一轮改动的成本，可以延后偿还；
#:   · performance 0.10 —— 最后一位：性能很少足以抵消行为风险，给低权重是为了
#:     防止「只快了一点点」的改动把闸门顶穿。
#: 权重可配；传入值会按总和归一，因此 ``{4, 3, 2, 1}`` 与
#: ``{0.4, 0.3, 0.2, 0.1}`` 等价。
DEFAULT_WEIGHTS = {
    "correctness": 0.45,
    "regression": 0.30,
    "maintainability": 0.15,
    "performance": 0.10,
}

#: 分数标尺：闭区间 ``[0, 100]``。越界不是「接近上限」，而是读数非法。
SCORE_MIN = 0.0
SCORE_MAX = 100.0

#: 总分与差值的量化位数。先量化再比较，避免 1e-16 级浮点噪声把「持平」
#: 误判成「提升」——这正是不确定判定的常见来源。
SCORE_DECIMALS = 6

#: 持平策略（明确结论：默认拒绝）。改它等于改闸门口径，测试会一起判红。
TIE_POLICY = "reject"

REASON_MERGED = "merged"
REASON_TIED = "score-tied"
#: 与判定层 ``self_eval_gate.REASON_DECREASED`` **同值**（下划线）。两层同名
#: 常量必须一义：否则 ``from .self_eval_gate_scorer import *`` 的再导出会悄悄
#: 改掉判定层的取值，把它的消息映射打空。
REASON_DECREASED = "score_decreased"
REASON_MISSING = "dimension-missing"
REASON_INVALID = "score-invalid"
REASON_WEIGHTS = "weights-invalid"

#: 原因码 -> 国际化 key（词条由 i18n 层维护，本模块不存任何自然语言文案）。
REASON_MESSAGE_KEYS = {
    REASON_MERGED: "core.self_eval_gate.reason.merged",
    REASON_TIED: "core.self_eval_gate.reason.score_tied",
    REASON_DECREASED: "core.self_eval_gate.reason.score_decreased",
    REASON_MISSING: "core.self_eval_gate.reason.dimension_missing",
    REASON_INVALID: "core.self_eval_gate.reason.score_invalid",
    REASON_WEIGHTS: "core.self_eval_gate.reason.weights_invalid",
}

#: 维度名 -> 国际化 key（展示维度时必须走词条，不得直接显示英文枚举值）。
DIMENSION_LABEL_KEYS = {
    "correctness": "core.self_eval_gate.dim.correctness",
    "regression": "core.self_eval_gate.dim.regression",
    "maintainability": "core.self_eval_gate.dim.maintainability",
    "performance": "core.self_eval_gate.dim.performance",
}

#: 证据项缺失时给 UI 用的提示 key（本模块只报「没有证据」，不编造证据）。
EVIDENCE_MISSING_KEY = "core.self_eval_gate.evidence.missing"

#: 总分上升但个别维度退化时的复核提示 key。
MASKED_REGRESSION_KEY = "core.self_eval_gate.review.masked_regression"

#: 「人工显式放行持平」专用 key：``allow_tie=True`` 时结论是**允许合入**，
#: 不能复用 ``score_tied`` 那条「不允许合入」的文案，否则报喜报丧反了。
TIED_ALLOWED_MESSAGE_KEY = "core.self_eval_gate.reason.score_tied_allowed"

#: 10 语种词条块（本地表）。占位符在各语种必须一致；``zh`` 一律简体，
#: ``zh-TW`` 是独立译文，**不得**回落到 ``zh``。安装路径与 ``routes_tools_v2``
#: 完全相同：导入时按 key/语种 ``setdefault``，官方语种文件里有就以文件为准。
I18N_TERMS = {
    "core.self_eval_gate.reason.merged": {"zh": "总分上升：{before} → {after}，允许合入", "en": "Total score increased: {before} → {after}; merge allowed", "ja": "総合スコアが上昇しました：{before} → {after}。マージを許可します", "ko": "총점이 상승했습니다: {before} → {after}. 병합이 허용됩니다", "es": "La puntuación total aumentó: {before} → {after}; se permite la fusión", "fr": "Score total en hausse : {before} → {after} ; fusion autorisée", "de": "Gesamtpunktzahl gestiegen: {before} → {after}; Zusammenführen erlaubt", "ru": "Итоговый балл вырос: {before} → {after}; слияние разрешено", "pt": "A pontuação total aumentou: {before} → {after}; fusão permitida", "zh-TW": "總分上升：{before} → {after}，允許合入"},
    "core.self_eval_gate.reason.score_tied": {"zh": "总分持平：{before} → {after}，按当前策略不合入", "en": "Total score unchanged: {before} → {after}; merge rejected by policy", "ja": "総合スコアが横ばいです：{before} → {after}。現在の方針ではマージしません", "ko": "총점이 동일합니다: {before} → {after}. 현재 정책상 병합하지 않습니다", "es": "La puntuación total no cambió: {before} → {after}; la política rechaza la fusión", "fr": "Score total inchangé : {before} → {after} ; la politique refuse la fusion", "de": "Gesamtpunktzahl unverändert: {before} → {after}; Zusammenführen laut Richtlinie abgelehnt", "ru": "Итоговый балл не изменился: {before} → {after}; слияние отклонено политикой", "pt": "A pontuação total não mudou: {before} → {after}; a política rejeita a fusão", "zh-TW": "總分持平：{before} → {after}，依目前策略不合入"},
    "core.self_eval_gate.reason.score_tied_allowed": {"zh": "总分持平：{before} → {after}，已按显式放行合入，需人工复核", "en": "Total score unchanged: {before} → {after}; merge allowed explicitly, manual review required", "ja": "総合スコアが横ばいです：{before} → {after}。明示的にマージを許可しましたが、人手による確認が必要です", "ko": "총점이 동일합니다: {before} → {after}. 명시적으로 병합을 허용했으나 수동 검토가 필요합니다", "es": "La puntuación total no cambió: {before} → {after}; fusión permitida de forma explícita, se requiere revisión manual", "fr": "Score total inchangé : {before} → {after} ; fusion autorisée explicitement, revue manuelle requise", "de": "Gesamtpunktzahl unverändert: {before} → {after}; Zusammenführen ausdrücklich erlaubt, manuelle Prüfung erforderlich", "ru": "Итоговый балл не изменился: {before} → {after}; слияние разрешено явно, требуется ручная проверка", "pt": "A pontuação total não mudou: {before} → {after}; fusão permitida explicitamente, revisão manual necessária", "zh-TW": "總分持平：{before} → {after}，已依顯式放行合入，需人工複核"},
    "core.self_eval_gate.reason.score_decreased": {"zh": "总分下降：{before} → {after}，不合入", "en": "Total score decreased: {before} → {after}; merge rejected", "ja": "総合スコアが下降しました：{before} → {after}。マージしません", "ko": "총점이 하락했습니다: {before} → {after}. 병합하지 않습니다", "es": "La puntuación total disminuyó: {before} → {after}; fusión rechazada", "fr": "Score total en baisse : {before} → {after} ; fusion refusée", "de": "Gesamtpunktzahl gesunken: {before} → {after}; Zusammenführen abgelehnt", "ru": "Итоговый балл снизился: {before} → {after}; слияние отклонено", "pt": "A pontuação total diminuiu: {before} → {after}; fusão rejeitada", "zh-TW": "總分下降：{before} → {after}，不合入"},
    "core.self_eval_gate.reason.dimension_missing": {"zh": "缺少维度读数：{dimensions}，视为不合入", "en": "Missing dimension readings: {dimensions}; treated as not merged", "ja": "次元の測定値がありません：{dimensions}。マージしない扱いです", "ko": "차원 측정값이 없습니다: {dimensions}. 병합하지 않는 것으로 처리합니다", "es": "Faltan lecturas de dimensiones: {dimensions}; se trata como no fusionado", "fr": "Lectures de dimensions manquantes : {dimensions} ; traité comme non fusionné", "de": "Fehlende Dimensionsmessungen: {dimensions}; gilt als nicht zusammengeführt", "ru": "Нет значений по измерениям: {dimensions}; считается неслитым", "pt": "Faltam leituras de dimensões: {dimensions}; tratado como não fundido", "zh-TW": "缺少維度讀數：{dimensions}，視為不合入"},
    "core.self_eval_gate.reason.score_invalid": {"zh": "读数非法，视为不合入：{detail}", "en": "Invalid reading; treated as not merged: {detail}", "ja": "測定値が不正です。マージしない扱いです：{detail}", "ko": "측정값이 올바르지 않습니다. 병합하지 않는 것으로 처리합니다: {detail}", "es": "Lectura no válida; se trata como no fusionado: {detail}", "fr": "Lecture invalide ; traité comme non fusionné : {detail}", "de": "Ungültige Messung; gilt als nicht zusammengeführt: {detail}", "ru": "Недопустимое значение; считается неслитым: {detail}", "pt": "Leitura inválida; tratado como não fundido: {detail}", "zh-TW": "讀數不合法，視為不合入：{detail}"},
    "core.self_eval_gate.reason.weights_invalid": {"zh": "权重非法，视为不合入：{detail}", "en": "Invalid weights; treated as not merged: {detail}", "ja": "重みが不正です。マージしない扱いです：{detail}", "ko": "가중치가 올바르지 않습니다. 병합하지 않는 것으로 처리합니다: {detail}", "es": "Pesos no válidos; se trata como no fusionado: {detail}", "fr": "Poids invalides ; traité comme non fusionné : {detail}", "de": "Ungültige Gewichte; gilt als nicht zusammengeführt: {detail}", "ru": "Недопустимые веса; считается неслитым: {detail}", "pt": "Pesos inválidos; tratado como não fundido: {detail}", "zh-TW": "權重不合法，視為不合入：{detail}"},
    "core.self_eval_gate.dim.correctness": {"zh": "正确性", "en": "Correctness", "ja": "正確性", "ko": "정확성", "es": "Corrección", "fr": "Exactitude", "de": "Korrektheit", "ru": "Корректность", "pt": "Correção", "zh-TW": "正確性"},
    "core.self_eval_gate.dim.regression": {"zh": "回归", "en": "Regression", "ja": "回帰", "ko": "회귀", "es": "Regresión", "fr": "Régression", "de": "Regression", "ru": "Регрессия", "pt": "Regressão", "zh-TW": "迴歸"},
    "core.self_eval_gate.dim.maintainability": {"zh": "可维护性", "en": "Maintainability", "ja": "保守性", "ko": "유지보수성", "es": "Mantenibilidad", "fr": "Maintenabilité", "de": "Wartbarkeit", "ru": "Сопровождаемость", "pt": "Manutenibilidade", "zh-TW": "可維護性"},
    "core.self_eval_gate.dim.performance": {"zh": "性能", "en": "Performance", "ja": "性能", "ko": "성능", "es": "Rendimiento", "fr": "Performance", "de": "Leistung", "ru": "Производительность", "pt": "Desempenho", "zh-TW": "效能"},
    "core.self_eval_gate.evidence.missing": {"zh": "该维度没有提供证据", "en": "No evidence was provided for this dimension", "ja": "この次元の根拠が提供されていません", "ko": "이 차원에 대한 근거가 제공되지 않았습니다", "es": "No se proporcionó evidencia para esta dimensión", "fr": "Aucune preuve n'a été fournie pour cette dimension", "de": "Für diese Dimension wurde kein Beleg geliefert", "ru": "Для этого измерения доказательства не предоставлены", "pt": "Nenhuma evidência foi fornecida para esta dimensão", "zh-TW": "該維度沒有提供證據"},
    "core.self_eval_gate.review.masked_regression": {"zh": "总分上升但以下维度退化，需人工复核：{dimensions}", "en": "Total score rose while these dimensions regressed; manual review required: {dimensions}", "ja": "総合スコアは上昇しましたが、次の次元が悪化しています。人手による確認が必要です：{dimensions}", "ko": "총점은 상승했지만 다음 차원이 퇴행했습니다. 수동 검토가 필요합니다: {dimensions}", "es": "La puntuación total subió pero estas dimensiones empeoraron; se requiere revisión manual: {dimensions}", "fr": "Le score total a augmenté mais ces dimensions ont régressé ; revue manuelle requise : {dimensions}", "de": "Gesamtpunktzahl gestiegen, aber diese Dimensionen sind schlechter geworden; manuelle Prüfung erforderlich: {dimensions}", "ru": "Итоговый балл вырос, но эти измерения ухудшились; требуется ручная проверка: {dimensions}", "pt": "A pontuação total subiu, mas estas dimensões regrediram; revisão manual necessária: {dimensions}", "zh-TW": "總分上升但以下維度退化，需人工複核：{dimensions}"},
}


def _register_terms():
    """把词条块补进 ``i18n._MESSAGES``（缺 key / 缺语种才补，不覆盖官方译文）。"""
    try:
        from .. import i18n as _i18n
        catalog = getattr(_i18n, "_MESSAGES", None)
        if not isinstance(catalog, dict):
            return
        for key, item in I18N_TERMS.items():
            slot = catalog.setdefault(key, {})
            if isinstance(slot, dict):
                for lang, text in item.items():
                    slot.setdefault(lang, text)
    except Exception:                                       # noqa: BLE001
        # i18n 尚未初始化不应该阻断评分器导入；词条块已在源码里可查。
        return


_register_terms()


class GateInputError(ValueError):
    """输入非法（fail-closed 的载体）。

    ``compare`` / ``should_merge`` 会把本异常转成「不合入」的失败报告，
    因此调用方即使不写 ``try`` 也不会被炸断流水线；``score`` 则原样抛出，
    让「只想要一个数」的调用方立刻看到输入错了。
    """

    def __init__(self, message: str, *, code: str = REASON_INVALID,
                 payload: Optional[dict] = None):
        self.code = str(code or REASON_INVALID)
        self.payload = dict(payload or {})
        super().__init__(message)


@dataclass(frozen=True)
class DimensionDelta:
    """单个维度的前后对照。

    ``evidence`` 是**候选侧**（after）原样带入的证据项：分数掉了，证据通常
    就在候选侧的评估输出里。证据缺失时保持空元组并记 ``detail``，绝不编造。
    """

    dimension: str
    before: Optional[float]
    after: Optional[float]
    delta: Optional[float]
    weight: Optional[float]
    weighted_delta: Optional[float]
    status: str                 # improved | equal | degraded | missing | invalid
    evidence: tuple = ()
    detail: str = ""


@dataclass(frozen=True)
class MergeDecision:
    """判定结果：``merged`` 是结论，其余字段回答「为什么」。"""

    merged: bool
    reason_code: str
    total_before: Optional[float]
    total_after: Optional[float]
    total_delta: Optional[float]
    weights: Mapping
    deductions: tuple = ()
    improvements: tuple = ()
    masked_regressions: tuple = ()
    tie: bool = False
    review_required: bool = False
    message_key: str = ""
    message_params: Mapping = field(default_factory=dict)

    @property
    def degraded_dimensions(self) -> tuple:
        """被扣分的维度名（固定顺序），给「为什么没合入」直接取用。"""
        return tuple(item.dimension for item in self.deductions)

    def as_dict(self) -> dict:
        """JSON 安全的结构化视图，便于落日志与事后复核。"""
        return {
            "merged": self.merged,
            "reason_code": self.reason_code,
            "total_before": self.total_before,
            "total_after": self.total_after,
            "total_delta": self.total_delta,
            "weights": dict(self.weights),
            "deductions": [_delta_dict(item) for item in self.deductions],
            "improvements": [_delta_dict(item) for item in self.improvements],
            "masked_regressions": list(self.masked_regressions),
            "tie": self.tie,
            "review_required": self.review_required,
            "message_key": self.message_key,
            "message_params": dict(self.message_params),
        }


def _delta_dict(item: DimensionDelta) -> dict:
    return {
        "dimension": item.dimension,
        "label_key": DIMENSION_LABEL_KEYS.get(item.dimension, item.dimension),
        "before": item.before,
        "after": item.after,
        "delta": item.delta,
        "weight": item.weight,
        "weighted_delta": item.weighted_delta,
        "status": item.status,
        "evidence": list(item.evidence),
        "detail": item.detail,
    }


def _finite_number(raw: Any) -> Optional[float]:
    """只认有限实数；``bool`` 是 ``int`` 子类，必须显式排除。"""
    if isinstance(raw, bool) or raw is None:
        return None
    if not isinstance(raw, (int, float)):
        return None
    value = float(raw)
    return value if math.isfinite(value) else None


def _quantize(value: float) -> float:
    """统一量化并消掉 ``-0.0``（它与 ``0.0`` 相等，但 repr 不同）。"""
    return round(float(value), SCORE_DECIMALS) + 0.0


def _score_value(raw: Any, dimension: str) -> float:
    """单维度读数：非数值/非有限/越界一律抛错，不做任何兜底猜测。"""
    value = _finite_number(raw)
    if value is None:
        raise GateInputError(
            "dimension %r score is not a finite number: %r" % (dimension, raw),
            code=REASON_INVALID,
            payload={"dimension": dimension,
                     "detail": "not a finite number: %r" % (raw,)})
    if value < SCORE_MIN or value > SCORE_MAX:
        raise GateInputError(
            "dimension %r score out of range [%s, %s]: %r"
            % (dimension, SCORE_MIN, SCORE_MAX, raw),
            code=REASON_INVALID,
            payload={"dimension": dimension,
                     "detail": "out of range [%s, %s]: %r"
                               % (SCORE_MIN, SCORE_MAX, raw)})
    return value


def _evidence(raw: Any, dimension: str) -> tuple:
    """证据项：``None`` / 单个字符串 / 字符串序列；其它类型显式判错。"""
    if raw is None:
        return ()
    if isinstance(raw, str):
        return (raw,)
    if isinstance(raw, (list, tuple)):
        out = []
        for item in raw:
            if not isinstance(item, str):
                raise GateInputError(
                    "evidence item of %r is not a string: %r" % (dimension, item),
                    code=REASON_INVALID,
                    payload={"dimension": dimension,
                             "detail": "evidence item is not a string: %r" % (item,)})
            out.append(item)
        return tuple(out)
    raise GateInputError(
        "evidence of %r must be str or a sequence of str, got %s"
        % (dimension, type(raw).__name__),
        code=REASON_INVALID,
        payload={"dimension": dimension,
                 "detail": "evidence has unsupported type: %s" % type(raw).__name__})


def _entry(raw: Any, dimension: str) -> tuple:
    """把一个维度条目归一成 ``(分数, 证据元组)``。

    支持两种写法（都要能解释「为什么」）::

        {"correctness": 88.0}
        {"correctness": {"score": 88.0, "evidence": ["suite: 812/812"]}}
    """
    if isinstance(raw, MappingABC):
        if "score" not in raw:
            raise GateInputError(
                "dimension %r entry has no 'score' key" % (dimension,),
                code=REASON_INVALID,
                payload={"dimension": dimension,
                         "detail": "entry mapping has no 'score' key"})
        return _score_value(raw["score"], dimension), _evidence(
            raw.get("evidence"), dimension)
    return _score_value(raw, dimension), ()


def _resolve_weights(weights: Optional[Mapping]) -> Mapping:
    """校验并按总和归一，返回只读权重表。

    归一的意义：调用方可以传 ``{4, 3, 2, 1}`` 这样的相对权重，总分仍落在
    ``[0, 100]``，不同配置下的分数才可比较。
    """
    raw = DEFAULT_WEIGHTS if weights is None else weights
    if not isinstance(raw, MappingABC):
        raise GateInputError(
            "weights must be a mapping, got %s" % type(raw).__name__,
            code=REASON_WEIGHTS,
            payload={"detail": "weights is not a mapping: %s"
                               % type(raw).__name__})
    missing = [name for name in DIMENSIONS if name not in raw]
    unknown = sorted(str(name) for name in raw if name not in DIMENSIONS)
    if missing or unknown:
        raise GateInputError(
            "weights keys mismatch: missing=%r unknown=%r" % (missing, unknown),
            code=REASON_WEIGHTS,
            payload={"detail": "missing=%r unknown=%r" % (missing, unknown)})
    values = []
    for name in DIMENSIONS:
        value = _finite_number(raw[name])
        if value is None or value < 0:
            raise GateInputError(
                "weight of %r must be a finite non-negative number: %r"
                % (name, raw[name]),
                code=REASON_WEIGHTS,
                payload={"detail": "weight of %r invalid: %r" % (name, raw[name])})
        values.append(value)
    total = math.fsum(values)
    if total <= 0:
        raise GateInputError(
            "weights sum must be > 0, got %r" % (total,),
            code=REASON_WEIGHTS,
            payload={"detail": "weights sum must be > 0, got %r" % (total,)})
    return MappingProxyType(
        {name: values[index] / total for index, name in enumerate(DIMENSIONS)})


def _score_side(side: Any, weights: Mapping) -> tuple:
    """单侧打分，返回 ``(总分, {维度: (分数, 证据)})``。

    缺维度是**独立错误码**，不是 0 分：缺测等于没测，必须能被点名。
    """
    if not isinstance(side, MappingABC):
        raise GateInputError(
            "score side must be a mapping, got %s" % type(side).__name__,
            code=REASON_INVALID,
            payload={"detail": "side is not a mapping: %s"
                               % type(side).__name__})
    missing = [name for name in DIMENSIONS if name not in side]
    if missing:
        raise GateInputError(
            "missing dimension readings: %r" % (missing,),
            code=REASON_MISSING,
            payload={"dimensions": tuple(missing)})
    unknown = sorted(str(name) for name in side if name not in DIMENSIONS)
    if unknown:
        raise GateInputError(
            "unknown dimensions: %r" % (unknown,),
            code=REASON_INVALID,
            payload={"detail": "unknown dimensions: %r" % (unknown,)})
    readings = {}
    contributions = []
    for name in DIMENSIONS:
        value, evidence = _entry(side[name], name)
        readings[name] = (value, evidence)
        contributions.append(weights[name] * value)
    return _quantize(math.fsum(contributions)), readings


def score(side: Any, *, weights: Optional[Mapping] = None) -> float:
    """单侧加权总分（``[0, 100]``，已量化）。

    输入非法时抛 ``GateInputError``——这是纯计算接口，不接受「猜一个数」。
    """
    resolved = _resolve_weights(weights)
    total, _readings = _score_side(side, resolved)
    return total


def _dimension_deltas(readings_before: Mapping, readings_after: Mapping,
                      weights: Mapping) -> tuple:
    """逐维度算差值（固定顺序），证据取候选侧。"""
    out = []
    for name in DIMENSIONS:
        before, _before_evidence = readings_before[name]
        after, after_evidence = readings_after[name]
        delta = _quantize(after - before)
        out.append(DimensionDelta(
            dimension=name,
            before=_quantize(before),
            after=_quantize(after),
            delta=delta,
            weight=_quantize(weights[name]),
            weighted_delta=_quantize(delta * weights[name]),
            status=_status(delta),
            evidence=tuple(after_evidence),
        ))
    return tuple(out)


def _status(delta: float) -> str:
    if delta > 0:
        return "improved"
    if delta < 0:
        return "degraded"
    return "equal"


def _decide(total_before: float, total_after: float, deltas: tuple,
            weights: Mapping, allow_tie: bool) -> MergeDecision:
    """判定主体：严格上升才合入；持平按 ``allow_tie``；下降永不放行。"""
    total_delta = _quantize(total_after - total_before)
    tie = total_delta == 0
    if total_delta > 0:
        merged, reason = True, REASON_MERGED
    elif tie:
        merged, reason = bool(allow_tie), REASON_TIED
    else:
        merged, reason = False, REASON_DECREASED
    deductions = tuple(item for item in deltas if item.status == "degraded")
    improvements = tuple(item for item in deltas if item.status == "improved")
    masked = tuple(item.dimension for item in deductions) if merged else ()
    # 合入但有个别维度退化，或靠 allow_tie 放行的持平：都必须留下复核标记，
    # 否则「总分涨了」会把局部损失盖住，这正是加权评分最危险的地方。
    review_required = bool(merged and (masked or tie))
    message_key = REASON_MESSAGE_KEYS[reason]
    if merged and tie:
        message_key = TIED_ALLOWED_MESSAGE_KEY
    params = {
        "before": total_before,
        "after": total_after,
        "total": total_after,
        "delta": total_delta,
        "dimensions": ", ".join(masked),
        "allow_tie": bool(allow_tie),
    }
    return MergeDecision(
        merged=merged,
        reason_code=reason,
        total_before=total_before,
        total_after=total_after,
        total_delta=total_delta,
        weights=MappingProxyType(dict(weights)),
        deductions=deductions,
        improvements=improvements,
        masked_regressions=masked,
        tie=tie,
        review_required=review_required,
        message_key=message_key,
        message_params=MappingProxyType(params),
    )


def _invalid_decision(exc: GateInputError, weights: Mapping,
                      allow_tie: bool) -> MergeDecision:
    """把输入错误转成失败报告（fail-closed：宁可拒绝，不可猜分）。"""
    missing = tuple(exc.payload.get("dimensions") or ())
    dimension = str(exc.payload.get("dimension") or "")
    deductions = []
    if exc.code == REASON_MISSING:
        deductions = [
            DimensionDelta(name, None, None, None, weights.get(name), None,
                           "missing", (), "missing reading")
            for name in missing
        ]
    elif dimension:
        deductions = [DimensionDelta(
            dimension, None, None, None, weights.get(dimension), None,
            "invalid", (), str(exc))]
    if missing:
        params = {"dimensions": ", ".join(missing)}
    elif dimension:
        params = {"dimension": dimension, "detail": str(exc)}
    else:
        params = {"detail": str(exc)}
    return MergeDecision(
        merged=False,
        reason_code=exc.code,
        total_before=None,
        total_after=None,
        total_delta=None,
        weights=MappingProxyType(dict(weights)),
        deductions=tuple(deductions),
        improvements=(),
        masked_regressions=(),
        tie=False,
        review_required=False,
        message_key=REASON_MESSAGE_KEYS.get(
            exc.code, REASON_MESSAGE_KEYS[REASON_INVALID]),
        message_params=MappingProxyType(params),
    )


def compare(before: Any, after: Any, *, weights: Optional[Mapping] = None,
            allow_tie: bool = False) -> MergeDecision:
    """比较改前/改后两侧，返回完整判定报告。

    参数
    ----
    before / after: ``{维度: 分数}`` 或 ``{维度: {"score": .., "evidence": [..]}}``。
    weights: 维度权重；缺省用 ``DEFAULT_WEIGHTS``，传入值按总和归一。
    allow_tie: 持平是否放行。**默认不放弃平**（见模块 docstring 的理由）；
       即便放行，报告仍会置 ``tie=True`` / ``review_required=True``。

    输入非法不抛异常，而是返回 ``merged=False`` 且带原因码与原始值的报告，
    保证闸门在坏输入上是「拒绝」而不是「崩掉」。
    """
    try:
        resolved = _resolve_weights(weights)
    except GateInputError as exc:
        return _invalid_decision(exc, {}, allow_tie)
    try:
        total_before, readings_before = _score_side(before, resolved)
        total_after, readings_after = _score_side(after, resolved)
    except GateInputError as exc:
        return _invalid_decision(exc, resolved, allow_tie)
    deltas = _dimension_deltas(readings_before, readings_after, resolved)
    return _decide(total_before, total_after, deltas, resolved, allow_tie)


def should_merge(before: Any, after: Any, *, weights: Optional[Mapping] = None,
                 allow_tie: bool = False) -> bool:
    """核心判定：总分严格上升才返回 ``True``。

    这是 ``compare(...).merged`` 的布尔快捷方式；要看「为什么没合入」，
    请直接用 ``compare`` 并读取 ``deductions`` / ``reason_code``。
    """
    return compare(before, after, weights=weights, allow_tie=allow_tie).merged
