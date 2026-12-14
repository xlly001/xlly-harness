# -*- coding: utf-8 -*-
"""自主动作权限边界（autonomy policy）：没人盯着时，一个动作怎么办。

定位
----
本模块只回答一个问题：**在没有人类实时监督的前提下，这个动作是本地直接做、
做完上报，还是必须停下来问人**。它不执行动作、不写状态、不读时钟、不联网、
不产生日志；同一个动作描述（``ActionSpec``）与同一份策略永远得到同一个
``Decision``，单测可以把每条分支钉死。

四态裁决
--------
``LOCAL_OK``     本地直接执行，无需询问；
``NEED_REPORT``  可以自主执行，但结束后必须上报；
``MUST_ASK``     执行前必须获得人工授权；
``UNKNOWN``      规则表里没有这个动作。

``UNKNOWN`` 是本模块最要紧的一条：**未匹配任何规则绝不退化成 ``LOCAL_OK``**。
规则匹配层（``evaluate``）对未注册动作一律返回 ``UNKNOWN``；策略层
（``decide``）再叠加默认裁决，默认裁决是 ``MUST_ASK``——
**这是默认裁决，不是替调用方拍板**；调用方若要「未匹配即拒绝执行」，把
``strict_default`` 显式打开即可，此时 ``Decision.hard_reject`` 为 ``True``。

判定维度
--------
每个动作描述带三个布尔维度，全部用 ``type(value) is bool`` 严格校验：

    writes_state   是否写盘 / 改状态；
    spends_money   是否可能产生费用；
    leaves_device  是否把数据发到本机之外。

``1`` / ``0`` / ``"1"`` / ``"true"`` / ``None`` 一律抛 ``InvalidFlagError``，
``reason_code`` 为 ``invalid_flag``。不接受 ``bool("false") == True`` 这种
静默错——「1 / True / "1" 必须分开」是项目既有判据。

冲突取严
--------
多条规则命中同一动作时，按 ``MUST_ASK > NEED_REPORT > LOCAL_OK`` 取更严的
一档；同档并列则按 ``rule_id`` 字典序取第一个，保证结果确定。**所有命中规则
都会完整写进 ``Decision.matched``**（每条带 ``rule_id`` 与自身裁决），
不只保留赢家——审计要看到冲突本身，而不是只看结论。

可审计
------
``Decision`` 带 ``decision`` / ``reason_code`` / ``reason`` / ``matched`` /
``inputs`` / ``default_used`` / ``apply_default`` / ``conflict`` /
``hard_reject``。``reason_code`` 是固定枚举（``ALL_REASON_CODES``），文案由
``reason`` 按 ``lang`` 渲染；``inputs`` 是参与判定的三个布尔维度原值（拷贝，
调用方改不动内部状态）。

**调用方该用哪个入口**
----------------------
``evaluate(spec)``
    只问「规则表怎么说」；未命中返回 ``UNKNOWN``，不叠加默认裁决。需要把
    「无规则」当成独立状态处理（审计、规则覆盖率统计、自建默认层）时用它。
``decide(spec)``
    面向实际执行决定；未命中给出最保守默认 ``MUST_ASK``。无人值守的运行时
    应当用它，并且必须读 ``reason_code`` 区分下面两种 ``MUST_ASK``：

    规则驱动：``reason_code=rule.must_ask``，``default_used=False``
        —— 规则明确要求停下来问人；
    兜底驱动：``reason_code=conservative_default``，``default_used=True``
        —— 压根没匹配到规则，保守起见问人。

    结论相同、原因不同；审计靠 ``reason_code`` 与 ``default_used`` 分开，
    否则看不出「它为什么停下来了」。

``apply_default`` 三态
----------------------
``None``（未传）  用策略默认 ``True``：叠加默认裁决；
``False``         显式关闭：只看规则，未命中即 ``UNKNOWN``；
``True``          显式开启：叠加默认裁决。

``None`` 不是「未传即默认」的又一次静默：它是签名声明值，生效结果是最严的
``MUST_ASK``（不是放行），生效值原样记录在 ``Decision.apply_default``，
且有 ``reason_code`` 可审计；``None`` 与 ``False`` 的输出不同（见测试）。

开关冲突的优先级
----------------
``apply_default=False`` 优先：不进入默认层，``strict_default`` 不生效，
未命中一律 ``UNKNOWN``。理由：调用方已显式要求「只看规则」，默认层上的
开关不应越过这一层。

不用内置 hash
-------------
规则键、缓存键、摘要一律不用内置 ``hash()``（``PYTHONHASHSEED`` 会让结果
跨进程漂移）；需要摘要时用 ``hashlib.sha256``，见 ``rules_digest()``。

国际化边界
----------
``I18N_ENTRIES`` 是本模块用到的全部词条，10 个预设语种齐全，占位符跨语种
一致（只有 ``{action}``）。本批**不直接改** ``xlly_harness/i18n.py`` 与
``i18n_data/*.py``，由文档 owner 合并后即可用 ``t()`` 取到文案。

零第三方依赖，纯标准库；本批仅 Windows 实跑。模块顶层不 import ``os`` /
``time`` / 任何网络模块（测试用 ``inspect`` + ``ast`` 断言）。
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping as _MappingABC
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, Iterable, Mapping, Optional, Tuple

__all__ = [
    "LOCAL_OK", "NEED_REPORT", "MUST_ASK", "UNKNOWN", "DECISIONS",
    "ACTION_DECISIONS", "FALLBACK_DECISION", "DIMENSIONS",
    "REASON_RULE_LOCAL_OK", "REASON_RULE_NEED_REPORT", "REASON_RULE_MUST_ASK",
    "REASON_NO_RULE_MATCHED", "REASON_CONSERVATIVE_DEFAULT",
    "REASON_STRICT_DEFAULT_REJECT", "ALL_REASON_CODES",
    "FLAG_ERROR_CODE", "InvalidFlagError", "ActionSpec", "Rule", "MatchedRule",
    "Decision", "AutonomyPolicy", "format_reason", "I18N_ENTRIES",
]

# ── 四态裁决：字符串常量，便于跨进程 / JSON 传输 ──────────────────
LOCAL_OK = "LOCAL_OK"        # 本地直接执行
NEED_REPORT = "NEED_REPORT"  # 自主执行，事后上报
MUST_ASK = "MUST_ASK"        # 执行前必须问人
UNKNOWN = "UNKNOWN"          # 规则表里没有这个动作

DECISIONS = (LOCAL_OK, NEED_REPORT, MUST_ASK, UNKNOWN)
#: 规则只允许直接给出前三态；``UNKNOWN`` 由「无规则命中」产生，不能由规则声明。
ACTION_DECISIONS = (LOCAL_OK, NEED_REPORT, MUST_ASK)

#: 默认裁决：最严的一档。这是默认裁决，不是替调用方拍板。
FALLBACK_DECISION = MUST_ASK

#: 判定维度（顺序固定，``Decision.inputs`` 按此顺序生成）。
DIMENSIONS = ("writes_state", "spends_money", "leaves_device")

#: 严重度：数字越大越严。只用于比较，不对外暴露为协议。
_SEVERITY = {LOCAL_OK: 0, NEED_REPORT: 1, MUST_ASK: 2}

# ── 理由码：稳定、可断言、可写日志（不是给用户看的文案）──────────
REASON_RULE_LOCAL_OK = "rule.local_ok"
REASON_RULE_NEED_REPORT = "rule.need_report"
REASON_RULE_MUST_ASK = "rule.must_ask"
REASON_NO_RULE_MATCHED = "no_rule_matched"
REASON_CONSERVATIVE_DEFAULT = "conservative_default"
REASON_STRICT_DEFAULT_REJECT = "strict_default_reject"

ALL_REASON_CODES: FrozenSet[str] = frozenset({
    REASON_RULE_LOCAL_OK,
    REASON_RULE_NEED_REPORT,
    REASON_RULE_MUST_ASK,
    REASON_NO_RULE_MATCHED,
    REASON_CONSERVATIVE_DEFAULT,
    REASON_STRICT_DEFAULT_REJECT,
})

#: 裁决 -> 理由码。规则自身不另立理由码，保证枚举封闭。
_DECISION_REASON = {
    LOCAL_OK: REASON_RULE_LOCAL_OK,
    NEED_REPORT: REASON_RULE_NEED_REPORT,
    MUST_ASK: REASON_RULE_MUST_ASK,
}

#: 标志位校验失败的唯一错误码。
FLAG_ERROR_CODE = "invalid_flag"


class InvalidFlagError(ValueError):
    """布尔维度 / 开关传了非 ``bool`` 值。

    ``reason_code`` 恒为 ``invalid_flag``；``field_name`` 指出是哪个字段，
    ``value`` 保留原值以便日志定位。``1`` / ``"1"`` / ``"true"`` 都走这里，
    不做任何「像布尔就转换」的宽容处理。
    """

    reason_code = FLAG_ERROR_CODE

    def __init__(self, field_name: str, value: Any) -> None:
        self.field_name = str(field_name)
        self.value = value
        super().__init__(
            "%s 必须是 bool，得到 %r（类型 %s）：1 / '1' / 'true' 必须分开"
            % (self.field_name, value, type(value).__name__))


def _check_bool(field_name: str, value: Any) -> bool:
    """严格布尔校验：只接受真正的 ``bool``，不接 ``int`` / ``str`` / ``None``。"""
    if type(value) is not bool:
        raise InvalidFlagError(field_name, value)
    return value


@dataclass(frozen=True)
class ActionSpec:
    """一个动作的只读描述：名称 + 三个严格布尔维度。

    ``action`` 只做非空字符串校验，不枚举——新动作无需改本模块。
    """

    action: str
    writes_state: bool
    spends_money: bool
    leaves_device: bool

    def __post_init__(self) -> None:
        if not isinstance(self.action, str) or not self.action.strip():
            raise ValueError("action 必须是非空字符串，得到 %r" % (self.action,))
        for name in DIMENSIONS:
            _check_bool(name, getattr(self, name))

    def as_inputs(self) -> Dict[str, bool]:
        """返回三个维度的原值拷贝（调用方改这个 dict 不影响本对象）。"""
        return {name: getattr(self, name) for name in DIMENSIONS}

    @classmethod
    def from_mapping(cls, mapping: Mapping[str, Any]) -> "ActionSpec":
        """从映射构造；缺字段或标志位非 ``bool`` 都显式报错，不做默认填充。"""
        if not isinstance(mapping, _MappingABC):
            raise TypeError("ActionSpec.from_mapping 需要映射，得到 %r"
                            % type(mapping).__name__)
        missing = [name for name in ("action",) + DIMENSIONS
                   if name not in mapping]
        if missing:
            raise ValueError("ActionSpec 缺少字段：%s" % ", ".join(missing))
        return cls(action=mapping["action"],
                   writes_state=mapping["writes_state"],
                   spends_money=mapping["spends_money"],
                   leaves_device=mapping["leaves_device"])


@dataclass(frozen=True)
class Rule:
    """一条命名规则：动作名命中且维度条件全部满足时生效。

    ``conditions`` 是维度子集上的相等约束（例如 ``{"leaves_device": True}``
    只覆盖会把数据发出本机的动作）；键必须是 ``DIMENSIONS`` 之一，值必须是
    严格 ``bool``。空条件表示只看动作名。
    """

    rule_id: str
    decision: str
    actions: FrozenSet[str]
    conditions: Mapping[str, bool] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.rule_id, str) or not self.rule_id.strip():
            raise ValueError("rule_id 必须是非空字符串，得到 %r"
                             % (self.rule_id,))
        if self.decision not in ACTION_DECISIONS:
            raise ValueError("rule %s 的 decision=%r 不在 %r 内"
                             % (self.rule_id, self.decision,
                                list(ACTION_DECISIONS)))
        try:
            action_set = frozenset(self.actions)
        except TypeError:
            raise ValueError("rule %s 的 actions 必须是字符串集合" % self.rule_id)
        if not action_set:
            raise ValueError("rule %s 的 actions 不能为空" % self.rule_id)
        for name in action_set:
            if not isinstance(name, str) or not name.strip():
                raise ValueError("rule %s 的 actions 含非法动作名 %r"
                                 % (self.rule_id, name))
        if not isinstance(self.conditions, _MappingABC):
            raise TypeError("rule %s 的 conditions 必须是映射" % self.rule_id)
        conditions = dict(self.conditions)
        for name, want in conditions.items():
            if name not in DIMENSIONS:
                raise ValueError("rule %s 的 conditions 含未知维度 %r"
                                 % (self.rule_id, name))
            _check_bool("conditions." + name, want)
        object.__setattr__(self, "actions", action_set)
        object.__setattr__(self, "conditions", conditions)

    def matches(self, spec: ActionSpec) -> bool:
        """动作名与全部维度条件都命中才算命中。"""
        if spec.action not in self.actions:
            return False
        for name, want in self.conditions.items():
            if getattr(spec, name) is not want:
                return False
        return True


@dataclass(frozen=True)
class MatchedRule:
    """命中的一条规则：审计只认 ``rule_id`` 与它自己的裁决。"""

    rule_id: str
    decision: str
    reason_code: str


@dataclass(frozen=True)
class Decision:
    """一次裁决的完整结果，字段全部可供审计与断言。

    ``default_used`` 为 ``True`` 表示没有规则命中、结论来自默认裁决；
    ``apply_default`` 是本次生效的默认层开关（``None`` 视作 ``True``）；
    ``conflict`` 表示命中规则多于一条；``hard_reject`` 只会在
    ``strict_default`` 开启且无规则命中时为 ``True``（拒绝执行，连人工确认
    也不放行）。
    """

    decision: str
    reason_code: str
    reason: str
    matched: Tuple[MatchedRule, ...]
    inputs: Mapping[str, bool]
    default_used: bool
    apply_default: bool
    conflict: bool
    hard_reject: bool

    @property
    def matched_rule_ids(self) -> Tuple[str, ...]:
        """命中规则的 id 元组（``matched`` 已按 ``rule_id`` 排序）。"""
        return tuple(item.rule_id for item in self.matched)


class AutonomyPolicy:
    """规则表 + 默认裁决；不持有任何全局状态。

    默认裁决是 ``MUST_ASK``——**这是默认裁决，不是替调用方拍板**。
    ``strict_default`` 是三态开关：

        ``None``  未传，用默认（不拒绝，只要求问人）；
        ``False`` 显式关闭（与 ``None`` 行为一致，但能被区分）；
        ``True``  显式开启：未匹配即拒绝执行。

    ``strict_default_explicit`` 用来区分「没传」与「传了 ``False``」。
    """

    def __init__(self, rules: Iterable[Rule] = (),
                 strict_default: Optional[bool] = None,
                 lang: str = "zh") -> None:
        if strict_default is not None:
            _check_bool("strict_default", strict_default)
        if not isinstance(lang, str) or not lang.strip():
            raise ValueError("lang 必须是非空字符串，得到 %r" % (lang,))
        collected = []
        seen = set()
        for rule in rules:
            if not isinstance(rule, Rule):
                raise TypeError("rules 元素必须是 Rule，得到 %r"
                                % type(rule).__name__)
            if rule.rule_id in seen:
                raise ValueError("重复的 rule_id：%s" % rule.rule_id)
            seen.add(rule.rule_id)
            collected.append(rule)
        self._rules = tuple(collected)
        self._strict_default = strict_default
        self._lang = lang

    @property
    def rules(self) -> Tuple[Rule, ...]:
        """只读规则表（保持构造时的顺序）。"""
        return self._rules

    @property
    def lang(self) -> str:
        """渲染 ``reason`` 的默认语种。"""
        return self._lang

    @property
    def strict_default_explicit(self) -> bool:
        """``strict_default`` 是否由调用方显式传过（``False`` 也算传过）。"""
        return self._strict_default is not None

    @property
    def strict_default(self) -> bool:
        """生效值：``None`` 按 ``False`` 处理。"""
        return bool(self._strict_default)

    @property
    def fallback_decision(self) -> str:
        """未匹配时的默认裁决（恒为最严的 ``MUST_ASK``）。"""
        return FALLBACK_DECISION

    def rules_digest(self) -> str:
        """规则表摘要：``sha256``，不用内置 ``hash()``。

        摘要覆盖 ``rule_id`` / ``decision`` / 排序后的动作名 / 排序后的条件，
        规则内容一变摘要就变，可作缓存键或审计指纹。
        """
        lines = []
        for rule in sorted(self._rules, key=lambda item: item.rule_id):
            actions = ",".join(sorted(rule.actions))
            conditions = ",".join("%s=%s" % (name, int(rule.conditions[name]))
                                  for name in sorted(rule.conditions))
            lines.append("%s|%s|%s|%s"
                         % (rule.rule_id, rule.decision, actions, conditions))
        payload = "\n".join(lines).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def evaluate(self, spec: Any, lang: Optional[str] = None) -> Decision:
        """``evaluate``：只看规则表，不叠加默认裁决；未命中返回 ``UNKNOWN``。

        需要把「无规则命中」当成独立状态处理时用本入口（审计、规则覆盖率
        统计、自建默认层）；面向实际执行请用 ``decide``。
        """
        return self._run(spec, apply_default=False, lang=lang)

    def decide(self, spec: Any, apply_default: Optional[bool] = None,
               lang: Optional[str] = None) -> Decision:
        """规则匹配 + 默认裁决；调用方该用哪个入口见模块 docstring。

        ``apply_default`` 三态：

            ``None``（未传）  用策略默认 ``True``：叠加默认裁决；
            ``False``         显式关闭：等价 ``evaluate``，未命中即 ``UNKNOWN``；
            ``True``          显式开启：叠加默认裁决。

        ``None`` 不是静默兜底：它是签名声明值，生效结果是最严的 ``MUST_ASK``，
        且生效值记录在 ``Decision.apply_default``。优先级固定为
        ``apply_default=False`` 优先——不进入默认层时 ``strict_default``
        不生效，未命中一律 ``UNKNOWN``；两个开关反向时的实测输出见测试
        ``ApplyDefaultTriStateTest``。
        """
        if apply_default is None:
            effective = True
        else:
            effective = _check_bool("apply_default", apply_default)
        return self._run(spec, apply_default=effective, lang=lang)

    # ── 内部实现 ──────────────────────────────────────────────
    def _run(self, spec: Any, apply_default: bool,
             lang: Optional[str]) -> Decision:
        descriptor = self._coerce_spec(spec)
        use_lang = self._lang if lang is None else lang
        if not isinstance(use_lang, str) or not use_lang.strip():
            raise ValueError("lang 必须是非空字符串，得到 %r" % (use_lang,))

        found = [rule for rule in self._rules if rule.matches(descriptor)]
        if found:
            winner = _strictest(found)
            matched = tuple(
                MatchedRule(item.rule_id, item.decision,
                            _DECISION_REASON[item.decision])
                for item in sorted(found, key=lambda rule: rule.rule_id))
            return self._build(
                decision=winner.decision,
                reason_code=_DECISION_REASON[winner.decision],
                descriptor=descriptor,
                matched=matched,
                lang=use_lang,
                default_used=False,
                apply_default=apply_default,
                conflict=len(found) > 1,
                hard_reject=False,
            )

        if apply_default is False:
            return self._build(
                decision=UNKNOWN,
                reason_code=REASON_NO_RULE_MATCHED,
                descriptor=descriptor,
                matched=(),
                lang=use_lang,
                default_used=False,
                apply_default=apply_default,
                conflict=False,
                hard_reject=False,
            )

        strict = self.strict_default
        return self._build(
            decision=FALLBACK_DECISION,
            reason_code=(REASON_STRICT_DEFAULT_REJECT if strict
                         else REASON_CONSERVATIVE_DEFAULT),
            descriptor=descriptor,
            matched=(),
            lang=use_lang,
            default_used=True,
            apply_default=apply_default,
            conflict=False,
            hard_reject=strict,
        )

    @staticmethod
    def _coerce_spec(spec: Any) -> ActionSpec:
        if isinstance(spec, ActionSpec):
            return spec
        if isinstance(spec, _MappingABC):
            return ActionSpec.from_mapping(spec)
        raise TypeError("spec 必须是 ActionSpec 或映射，得到 %r"
                        % type(spec).__name__)

    @staticmethod
    def _build(decision: str, reason_code: str, descriptor: ActionSpec,
               matched: Tuple[MatchedRule, ...], lang: str,
               default_used: bool, apply_default: bool, conflict: bool,
               hard_reject: bool) -> Decision:
        return Decision(
            decision=decision,
            reason_code=reason_code,
            reason=format_reason(reason_code, lang, action=descriptor.action),
            matched=matched,
            inputs=descriptor.as_inputs(),
            default_used=default_used,
            apply_default=apply_default,
            conflict=conflict,
            hard_reject=hard_reject,
        )


def _strictest(rules: Iterable[Rule]) -> Rule:
    """冲突取严：严重度高者胜；同档按 ``rule_id`` 字典序（确定性）。"""
    winner = None
    for rule in rules:
        if winner is None:
            winner = rule
            continue
        mine = _SEVERITY[rule.decision]
        best = _SEVERITY[winner.decision]
        if mine > best or (mine == best and rule.rule_id < winner.rule_id):
            winner = rule
    if winner is None:
        raise ValueError("_strictest 需要至少一条规则")
    return winner


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*.py）────────
#: 理由码 -> 词条。10 语种齐全，占位符只有 ``{action}``。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.autonomy_policy.reason.rule_local_ok": {
        "zh": "动作 {action} 命中本地直接执行规则：三个维度均允许，无人值守时可直接执行",
        "en": "Action {action} matched a local-execution rule: all dimensions permit it, so it may run unattended",
        "ja": "アクション {action} はローカル直接実行ルールに一致しました。全次元が許可されているため無人でも実行できます",
        "ko": "작업 {action}이(가) 로컬 직접 실행 규칙과 일치했습니다. 모든 차원이 허용되어 무인 상태에서도 실행할 수 있습니다",
        "es": "La acción {action} coincide con una regla de ejecución local; todas las dimensiones lo permiten y puede ejecutarse sin supervisión",
        "fr": "L'action {action} correspond à une règle d'exécution locale ; toutes les dimensions l'autorisent, elle peut s'exécuter sans supervision",
        "de": "Aktion {action} entspricht einer Regel für lokale Ausführung; alle Dimensionen erlauben sie, daher ist ein unbeaufsichtigter Lauf zulässig",
        "ru": "Действие {action} соответствует правилу локального выполнения; все измерения разрешают запуск без присмотра",
        "pt": "A ação {action} corresponde a uma regra de execução local; todas as dimensões permitem, então pode rodar sem supervisão",
        "zh-TW": "動作 {action} 命中本機直接執行規則：三個維度均允許，無人值守時可直接執行",
    },
    "core.autonomy_policy.reason.rule_need_report": {
        "zh": "动作 {action} 命中「先执行后上报」规则：可以自主执行，但结束后必须上报",
        "en": "Action {action} matched a run-then-report rule: it may run autonomously, but must be reported afterwards",
        "ja": "アクション {action} は「実行後に報告」ルールに一致しました。自律実行は可能ですが、終了後に必ず報告が必要です",
        "ko": "작업 {action}이(가) '실행 후 보고' 규칙과 일치했습니다. 자율 실행은 가능하지만 완료 후 반드시 보고해야 합니다",
        "es": "La acción {action} coincide con una regla de ejecutar-y-reportar; puede ejecutarse de forma autónoma, pero debe informarse después",
        "fr": "L'action {action} correspond à une règle « exécuter puis signaler » ; elle peut s'exécuter de façon autonome, mais doit être signalée ensuite",
        "de": "Aktion {action} entspricht einer Regel „ausführen, dann melden“; sie darf autonom laufen, muss aber danach gemeldet werden",
        "ru": "Действие {action} соответствует правилу «выполнить и сообщить»; запуск автономен, но после завершения нужен отчёт",
        "pt": "A ação {action} corresponde a uma regra de executar-e-reportar; pode rodar de forma autônoma, mas deve ser reportada depois",
        "zh-TW": "動作 {action} 命中「先執行後上報」規則：可以自主執行，但結束後必須上報",
    },
    "core.autonomy_policy.reason.rule_must_ask": {
        "zh": "动作 {action} 命中「必须先问」规则：执行前必须获得人工授权，不得静默继续",
        "en": "Action {action} matched a must-ask rule: human authorization is required before execution; do not continue silently",
        "ja": "アクション {action} は「事前確認必須」ルールに一致しました。実行前に人による承認が必要で、黙って続行してはいけません",
        "ko": "작업 {action}이(가) '반드시 질문' 규칙과 일치했습니다. 실행 전에 사람의 승인이 필요하며 조용히 계속해서는 안 됩니다",
        "es": "La acción {action} coincide con una regla de consulta obligatoria; se requiere autorización humana antes de ejecutar y no se debe continuar en silencio",
        "fr": "L'action {action} correspond à une règle d'autorisation obligatoire ; une autorisation humaine est requise avant l'exécution, sans poursuite silencieuse",
        "de": "Aktion {action} entspricht einer Regel „vorher fragen“; vor der Ausführung ist eine menschliche Freigabe nötig, kein stilles Fortsetzen",
        "ru": "Действие {action} соответствует правилу «обязательно спросить»; перед выполнением нужно разрешение человека, молча продолжать нельзя",
        "pt": "A ação {action} corresponde a uma regra de consulta obrigatória; é necessária autorização humana antes da execução, sem prosseguir em silêncio",
        "zh-TW": "動作 {action} 命中「必須先問」規則：執行前必須取得人工授權，不得靜默繼續",
    },
    "core.autonomy_policy.reason.no_rule_matched": {
        "zh": "动作 {action} 未匹配任何规则，裁决为 UNKNOWN；绝不退化为 LOCAL_OK",
        "en": "Action {action} matched no rule, so the decision is UNKNOWN; it never degrades to LOCAL_OK",
        "ja": "アクション {action} はどのルールにも一致せず、判定は UNKNOWN です。LOCAL_OK に退化することはありません",
        "ko": "작업 {action}은(는) 어떤 규칙과도 일치하지 않아 판정이 UNKNOWN입니다. LOCAL_OK로 퇴화하지 않습니다",
        "es": "La acción {action} no coincide con ninguna regla; la decisión es UNKNOWN y nunca degrada a LOCAL_OK",
        "fr": "L'action {action} ne correspond à aucune règle ; la décision est UNKNOWN et ne dégénère jamais en LOCAL_OK",
        "de": "Aktion {action} entspricht keiner Regel; die Entscheidung ist UNKNOWN und fällt niemals auf LOCAL_OK zurück",
        "ru": "Действие {action} не соответствует ни одному правилу; решение UNKNOWN и никогда не превращается в LOCAL_OK",
        "pt": "A ação {action} não corresponde a nenhuma regra; a decisão é UNKNOWN e nunca degrada para LOCAL_OK",
        "zh-TW": "動作 {action} 未匹配任何規則，裁決為 UNKNOWN；絕不退化成 LOCAL_OK",
    },
    "core.autonomy_policy.reason.conservative_default": {
        "zh": "动作 {action} 未匹配任何规则，按最保守默认裁决为 MUST_ASK（需人工确认）",
        "en": "Action {action} matched no rule; the conservative default is MUST_ASK (human confirmation required)",
        "ja": "アクション {action} はどのルールにも一致しないため、最も保守的な既定値 MUST_ASK（人による確認が必要）とします",
        "ko": "작업 {action}은(는) 어떤 규칙과도 일치하지 않아 가장 보수적인 기본값 MUST_ASK(사람 확인 필요)로 판정합니다",
        "es": "La acción {action} no coincide con ninguna regla; el valor predeterminado conservador es MUST_ASK (se requiere confirmación humana)",
        "fr": "L'action {action} ne correspond à aucune règle ; la valeur par défaut conservatrice est MUST_ASK (confirmation humaine requise)",
        "de": "Aktion {action} entspricht keiner Regel; der konservative Standard ist MUST_ASK (menschliche Bestätigung erforderlich)",
        "ru": "Действие {action} не соответствует ни одному правилу; консервативное значение по умолчанию — MUST_ASK (нужно подтверждение человека)",
        "pt": "A ação {action} não corresponde a nenhuma regra; o padrão conservador é MUST_ASK (confirmação humana necessária)",
        "zh-TW": "動作 {action} 未匹配任何規則，依最保守預設裁決為 MUST_ASK（需人工確認）",
    },
    "core.autonomy_policy.reason.strict_default_reject": {
        "zh": "动作 {action} 未匹配任何规则且 strict_default 已开启，直接拒绝执行（连人工确认也不放行）",
        "en": "Action {action} matched no rule and strict_default is on, so execution is rejected outright (even human confirmation cannot proceed)",
        "ja": "アクション {action} はどのルールにも一致せず strict_default が有効なため、実行を即座に拒否します（人による確認でも進めません）",
        "ko": "작업 {action}은(는) 어떤 규칙과도 일치하지 않고 strict_default가 켜져 있어 실행을 즉시 거부합니다(사람 확인으로도 진행 불가)",
        "es": "La acción {action} no coincide con ninguna regla y strict_default está activo, así que se rechaza la ejecución de inmediato (ni la confirmación humana permite continuar)",
        "fr": "L'action {action} ne correspond à aucune règle et strict_default est actif ; l'exécution est refusée d'emblée (même une confirmation humaine ne permet pas de continuer)",
        "de": "Aktion {action} entspricht keiner Regel und strict_default ist aktiv; die Ausführung wird sofort abgelehnt (auch eine menschliche Bestätigung hilft nicht weiter)",
        "ru": "Действие {action} не соответствует ни одному правилу, а strict_default включён; выполнение сразу отклоняется (даже подтверждение человека не поможет)",
        "pt": "A ação {action} não corresponde a nenhuma regra e strict_default está ativo; a execução é rejeitada de imediato (nem a confirmação humana permite continuar)",
        "zh-TW": "動作 {action} 未匹配任何規則且 strict_default 已開啟，直接拒絕執行（連人工確認也不放行）",
    },
}

#: 理由码 -> 词条键。
_REASON_TEXT_KEYS = {
    REASON_RULE_LOCAL_OK: "core.autonomy_policy.reason.rule_local_ok",
    REASON_RULE_NEED_REPORT: "core.autonomy_policy.reason.rule_need_report",
    REASON_RULE_MUST_ASK: "core.autonomy_policy.reason.rule_must_ask",
    REASON_NO_RULE_MATCHED: "core.autonomy_policy.reason.no_rule_matched",
    REASON_CONSERVATIVE_DEFAULT:
        "core.autonomy_policy.reason.conservative_default",
    REASON_STRICT_DEFAULT_REJECT:
        "core.autonomy_policy.reason.strict_default_reject",
}


def format_reason(reason_code: str, lang: str = "zh", **params: Any) -> str:
    """按语种渲染理由文案；缺语种回退 ``en``，缺词条返回中性标记。

    第一个形参是 ``reason_code``（不是 ``key``）。占位符由调用方传入，
    缺参数时返回未格式化的原文，不让渲染异常打断裁决链路。
    """
    text_key = _REASON_TEXT_KEYS.get(reason_code)
    if text_key is None:
        raise KeyError("未知 reason_code：%r" % (reason_code,))
    entry = I18N_ENTRIES.get(text_key, {})
    template = entry.get(lang) or entry.get("en") or ""
    if not template:
        return "[autonomy_policy:missing:%s]" % text_key
    try:
        return template.format(**params)
    except (KeyError, IndexError):
        return template
