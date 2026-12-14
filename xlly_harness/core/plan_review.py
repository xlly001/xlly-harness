# -*- coding: utf-8 -*-
"""动手之前先把自己的计划过一遍：缺料 / 依赖成环 / 步骤不可逆 / 超预算。

定位
----
``review_plan`` 只做**静态计划体检**：输入一张计划（步骤列表 + 外部供给 +
预算），输出四态结论与**逐项 findings**。它不执行步骤、不写盘、不建事件、
不读时钟、不联网；纯标准库，任何界面与平台都可安全调用。

四态与优先级（固定，不可调换）
------------------------------
=================  ==========================================================
``BLOCKED``        结构上做不了：依赖成环、自依赖、计划规模超限
``NEEDS_INPUT``    缺料：``requires`` 里的产物没有产出者，也不在 ``provided`` 里
``RISKY``          能做但有需要人点头的项：不可逆步骤、超预算、成本不可信
``READY``          没有以上任何问题，可以直接开工
=================  ==========================================================

优先级 **BLOCKED > NEEDS_INPUT > RISKY > READY**：同时存在环与缺料时结论是
``BLOCKED``（结构错误比补料更靠前，补了料也跑不通）。实现上由
:func:`_verdict` 按固定顺序取证；它接收的是**已聚合的 finding code 集合**
（``set`` / ``frozenset``），不是 findings 列表，因此返回值与排列顺序无关。

结论的可执行性（调用方按此分派，不要自行解释）
----------------------------------------------
* ``READY``：可直接执行。
* ``RISKY``：**可执行，但要求执行前有人确认**——不可逆步骤要人点头，超预算
  要么调预算、要么缩范围，成本不可信要么补报价、要么接受上限。RISKY 不是
  「不要执行」；若一项在结构上无法执行，它必须归入 ``BLOCKED``。
* ``NEEDS_INPUT`` 与 ``BLOCKED``：不可执行（前者等人补料，后者需改计划）。

**``RISKY`` 只表示「需人工知悉后决定是否继续」，不表示预算已获批。** 额度是
硬约束，放行判定权在 ``spend_predictor`` / 配额层；本模块只做判定与标注
（``budget_verdict`` / ``over_by``），不签发任何许可。下游不得把 ``RISKY``
读成「人工点过头了，可以超预算」——那会把这个模块变成绕过额度控制的通道。
超预算的差额只以信封顶层 ``over_by``（整数分，计划级；``None`` 表示无从
计算）暴露，调度层直接读该字段，不要从文案或 finding 的 ``detail`` 里再解析。

四种关键叠加的实测边界（每条都有测试钉住，不靠推理）
----------------------------------------------------
==============================  ===============  ==================================
环 + 缺料 + 不可逆              ``BLOCKED``      结构错误优先
缺料 + 不可逆                   ``NEEDS_INPUT``  先补料，再谈风险
缺料 + 超预算                   ``NEEDS_INPUT``  同上
不可逆 + 超预算                 ``RISKY``        二者都可经人工确认/调参消化
==============================  ===============  ==================================

「不可逆 + 超预算 → RISKY」是对外契约明确规定的：原需求把 RISKY 定义为
「能做但有**不可逆或超预算**项，需要人点头」，把超预算放进 RISKY 而不是
BLOCKED。理由是这两种问题在计划层都有可操作的解法（不可逆 → 人工确认；
超预算 → 调预算或缩范围），而 ``BLOCKED`` 留给「改计划也绕不开」的结构错误
（成环、自依赖、规模超限）。若下游要求超预算即不可执行，应在调用侧把
``over_budget`` 升级为阻断，而不是让本模块偷偷改口径。


逐项 findings（禁止只给总分）
-----------------------------
每条 finding 固定含 ``step_id`` / ``code`` / ``detail`` / ``severity``：

* ``step_id`` 必属计划中真实存在的步骤；``0`` 专指**计划级**（如规模超限、
  ``provided`` 未声明），不会出现指向不存在步骤的悬空定位。
* ``code`` 是固定枚举，见 :data:`FINDING_CODES`；新增码必须同时补词条与测试。
* ``detail`` 是给人读的本地化说明（走 :func:`_tr`），不是机器码。
* ``severity`` 只有 ``blocker`` / ``warning`` 两档，与四态解耦：同为
  ``warning`` 的项可能分别落在 ``NEEDS_INPUT`` 与 ``RISKY``。

本模块**不产出**「整体 62 分」「建议重做」之类的无定位结论：没有定位就没有
可执行动作，调用方也无法把问题退回给具体步骤。

不可逆：``None`` 与 ``False`` 必须分开
--------------------------------------
``irreversible=True`` → 必出一条 ``irreversible_step``，结论不低于 ``RISKY``。
``irreversible=False`` → 明确声明可逆，不报。
``irreversible=None``（字段缺失或显式 ``None``）→ 必出一条
``undeclared_reversibility``：**「没说」不等于「可逆」**，不能静默当成可逆。
未声明项不升级结论（契约只要求如实报出），但它永远不会被计入「已声明可逆」。

缺料与 ``provided`` 的两种空
---------------------------
``provided=None``（未提供 / 未声明外部供给）与 ``provided=frozenset()``
（明确声明「没有任何外部供给」）是两件事：前者额外产出计划级
``provided_unknown``，后者不产出。两种情况下，真正缺的产物都会产出
``missing_input``，只是前者的说明里会点明「外部供给未声明」。

**本模块不区分「缺外部输入」与「上游产出链断裂」**：静态计划里两者都表现为
「某个步骤的 ``requires`` 找不到产出者」，统一报 ``missing_input`` /
``NEEDS_INPUT``。缺料 finding 定位在**缺口本身**（哪个步骤、哪个产物），
而不是沿链回溯到根因；调用方若要决定「该问人还是该改计划」，需结合
``provided`` 是否声明了该产物、缺口是否位于内部产出链上自行判断。本模块
不替调用方做这个判断，也不会把链路断裂伪装成结构阻断（``BLOCKED`` 只由
成环/自依赖/规模超限产生）。


环检测
------
不 import 任何既有图模块，按本模块的小规模前提自己实现（步数上限
:data:`MAX_STEPS`，默认 200（未标定，调用方应按任务规模覆盖），超出直接
``too_large`` 并停止后续分析）；**覆盖 ``max_steps`` 合法且被鼓励**，本模块
不为 200 背书。
依赖边方向：``A requires X`` 且 ``B produces X`` ⇒ ``A`` 依赖 ``B``（``B`` 先跑）。
环的 ``detail`` 给出**环上的具体 step_id 序列**（首尾相接），起点取环中最小
``step_id`` 以保证同一张计划在任意哈希种子下输出一致。自环（步骤 require
自己 produce 的产物）单独报 ``self_dependency``，不混进 ``dependency_cycle``。

预算
----
``est_cost`` 单位是**整数分**，禁止浮点与 ``round()``。``None`` 不参与求和，
但必须产出 ``unknown_cost``——否则 ``total_cost`` 就是一个把缺失当零的假读数。
负数产出 ``invalid_cost``，同样不参与求和。``budget`` 为 ``None`` 表示不设上限，
此时只报总成本、不出 ``over_budget``。

预算比对结果独立放在 ``budget_verdict``，取值固定为：

* ``"unlimited"``：未设预算，不做比对；
* ``"within"``：成本**全部已知**且 ``total_cost <= budget``；
* ``"over"``：已知成本合计已超预算（成本不全时也成立：非负成本只会让总额更大，
  已超即必然超）；
* ``"indeterminate"``：成本不全（``cost_complete=False``）且已知部分未超预算。

``indeterminate`` 时 ``over_by`` 为 ``None``——**绝不在「不知道总成本」时
给出「没超预算」的乐观结论**；这与「用已知小计冒充总额」属于同一类错误。

两个字段恒满足以下一致性（调度层可直接断言，见单测
``test_budget_verdict_and_over_by_are_consistent``）：

* ``"over"`` ⟺ ``over_by`` 为**正整数**（超出多少分）；
* ``"within"`` / ``"unlimited"`` → ``over_by == 0``；
* ``"indeterminate"`` → ``over_by is None``（**不是** ``0``，也不是猜出来的
  差值；成本不全时「超了多少」无从计算）。

``over_by`` 是结果信封的**顶层结构化字段**，不是只存在于文案里的句子。


用户可见文案
------------
一条文本一个 key（``plan.review.*``），模块内自带 10 语种词条块
:data:`MESSAGES` 作为「词条尚未合并进 ``i18n`` 语种文件」时的兜底；
:func:`_tr` 优先走 ``xlly_harness.i18n.t``，取不到再按当前语言查本表，最后退
英文。合并口径：把同名 key 原样抄进 ``i18n.py``（zh/en）与
``i18n_data/<lang>.py`` 即可，调用方无需改动。辅助函数第一个形参刻意命名
为 ``msg_key``（不叫 ``key``），避免 ``kw`` 里出现 ``key=...`` 时撞成
``got multiple values for argument 'key'``。

本模块不 import ``os`` / ``sys`` / ``platform``，没有平台分支；本批仅在
Windows 实跑（如实说明，不宣称其他平台已验证）。
"""
from __future__ import annotations

from collections.abc import Mapping

__all__ = [
    "READY", "NEEDS_INPUT", "BLOCKED", "RISKY", "VERDICT_ORDER",
    "FINDING_CODES", "SEVERITIES", "MAX_STEPS", "MAX_CYCLES",
    "BUDGET_UNLIMITED", "BUDGET_WITHIN", "BUDGET_OVER",
    "BUDGET_INDETERMINATE", "BUDGET_VERDICTS",
    "F_TOO_LARGE", "F_MISSING_INPUT", "F_PROVIDED_UNKNOWN",
    "F_SELF_DEPENDENCY", "F_DEPENDENCY_CYCLE", "F_IRREVERSIBLE_STEP",
    "F_UNDECLARED_REVERSIBILITY", "F_OVER_BUDGET", "F_INVALID_COST",
    "F_UNKNOWN_COST",
    "MESSAGES", "PlanReviewConfigError", "review_plan",
]

# ── 四态结论 ─────────────────────────────────────────────────────

READY = "READY"
NEEDS_INPUT = "NEEDS_INPUT"
BLOCKED = "BLOCKED"
RISKY = "RISKY"

#: 固定优先级，从高到低；``_verdict`` 按此顺序取证，与 findings 排列无关。
VERDICT_ORDER = (BLOCKED, NEEDS_INPUT, RISKY, READY)

# ── finding 码（固定枚举）────────────────────────────────────────

F_TOO_LARGE = "too_large"
F_MISSING_INPUT = "missing_input"
F_PROVIDED_UNKNOWN = "provided_unknown"
F_SELF_DEPENDENCY = "self_dependency"
F_DEPENDENCY_CYCLE = "dependency_cycle"
F_IRREVERSIBLE_STEP = "irreversible_step"
F_UNDECLARED_REVERSIBILITY = "undeclared_reversibility"
F_OVER_BUDGET = "over_budget"
F_INVALID_COST = "invalid_cost"
F_UNKNOWN_COST = "unknown_cost"

FINDING_CODES = (
    F_TOO_LARGE, F_MISSING_INPUT, F_PROVIDED_UNKNOWN, F_SELF_DEPENDENCY,
    F_DEPENDENCY_CYCLE, F_IRREVERSIBLE_STEP, F_UNDECLARED_REVERSIBILITY,
    F_OVER_BUDGET, F_INVALID_COST, F_UNKNOWN_COST,
)

# ── 严重度（与四态解耦）──────────────────────────────────────────

SEVERITY_BLOCKER = "blocker"
SEVERITY_WARNING = "warning"
SEVERITIES = (SEVERITY_BLOCKER, SEVERITY_WARNING)

_SEVERITY = {
    F_TOO_LARGE: SEVERITY_BLOCKER,
    F_SELF_DEPENDENCY: SEVERITY_BLOCKER,
    F_DEPENDENCY_CYCLE: SEVERITY_BLOCKER,
    F_MISSING_INPUT: SEVERITY_WARNING,
    F_PROVIDED_UNKNOWN: SEVERITY_WARNING,
    F_IRREVERSIBLE_STEP: SEVERITY_WARNING,
    F_UNDECLARED_REVERSIBILITY: SEVERITY_WARNING,
    F_OVER_BUDGET: SEVERITY_WARNING,
    F_INVALID_COST: SEVERITY_WARNING,
    F_UNKNOWN_COST: SEVERITY_WARNING,
}

#: 归入 ``BLOCKED`` 的码：结构上做不了。
_BLOCKING_CODES = frozenset({F_TOO_LARGE, F_SELF_DEPENDENCY,
                             F_DEPENDENCY_CYCLE})
#: 归入 ``NEEDS_INPUT`` 的码：缺料，需要人补。
_INPUT_CODES = frozenset({F_MISSING_INPUT})
#: 归入 ``RISKY`` 的码：能做，但要人点头。
_RISK_CODES = frozenset({F_IRREVERSIBLE_STEP, F_OVER_BUDGET,
                         F_INVALID_COST, F_UNKNOWN_COST})

#: 计划步数上限默认值：**默认 200（未标定，调用方应按任务规模覆盖）**。
#: 取 200 只是「再大的人工计划已经很难逐条核对」的工程判断，**无评测支撑**；
#: 调用方用 ``review_plan(..., max_steps=N)`` 覆盖它是**合法且被鼓励的**，
#: 本模块不为 200 背书，也不把它当成任何执行器的物理上限。
MAX_STEPS = 200
#: 环枚举条数上限：防止稠密图把体检变成 CPU 黑洞（超出仅意味着未列全）。
#: 同样是未标定经验值，只影响「列出几个环」，不影响 ``BLOCKED`` 结论。
MAX_CYCLES = 32

#: 预算比对结论（见 ``budget_verdict``）。
BUDGET_UNLIMITED = "unlimited"
BUDGET_WITHIN = "within"
BUDGET_OVER = "over"
BUDGET_INDETERMINATE = "indeterminate"
BUDGET_VERDICTS = (BUDGET_UNLIMITED, BUDGET_WITHIN, BUDGET_OVER,
                   BUDGET_INDETERMINATE)

_I18N_PREFIX = "plan.review"

# ── 用户可见文案：10 语种词条块（占位符跨语种一致）─────────────────
#
# 处置说明：本批任务被限定为「只新建两个文件」，因此词条先随模块交付；
# 合并时把下面的同名 key 原样抄进 `xlly_harness/i18n.py` 的 zh/en 分区，
# 以及 `xlly_harness/i18n_data/{ja,ko,es,fr,de,ru,pt,zh_tw}.py`。
# 合并前 `_tr` 按「i18n.t → 本表 → 英文」三级兜底，界面不会露出裸 key。

MESSAGES = {
    "plan.review.verdict.ready": {
        "zh": "计划可执行：{steps} 步，无阻断项（{findings} 项提示）",
        "en": "plan is executable: {steps} step(s), no blockers ({findings} finding(s))",
        "ja": "計画は実行可能です：{steps} ステップ、阻害要因なし（{findings} 件の指摘）",
        "ko": "계획 실행 가능: {steps}단계, 차단 항목 없음(지적 {findings}건)",
        "es": "el plan es ejecutable: {steps} paso(s), sin bloqueos ({findings} hallazgo(s))",
        "fr": "le plan est exécutable : {steps} étape(s), aucun blocage ({findings} constat(s))",
        "de": "Plan ist ausführbar: {steps} Schritt(e), keine Blocker ({findings} Hinweis(e))",
        "ru": "план выполним: шагов — {steps}, блокирующих пунктов нет (замечаний — {findings})",
        "pt": "o plano é executável: {steps} passo(s), sem bloqueios ({findings} achado(s))",
        "zh-TW": "計畫可執行：{steps} 步，無阻斷項（{findings} 項提示）",
    },
    "plan.review.verdict.needs_input": {
        "zh": "计划缺料：{steps} 步中有需要外部补给的输入（{findings} 项提示）",
        "en": "plan needs input: some of the {steps} step(s) require material not produced in the plan ({findings} finding(s))",
        "ja": "計画に入力不足があります：{steps} ステップの一部に外部供給が必要です（{findings} 件の指摘）",
        "ko": "계획에 입력이 부족합니다: {steps}단계 중 일부가 외부 공급을 필요로 합니다(지적 {findings}건)",
        "es": "al plan le faltan entradas: algunos de los {steps} paso(s) requieren material externo ({findings} hallazgo(s))",
        "fr": "le plan manque d'entrées : certaines des {steps} étape(s) exigent un apport externe ({findings} constat(s))",
        "de": "Dem Plan fehlen Eingaben: einige der {steps} Schritt(e) benötigen externe Zulieferung ({findings} Hinweis(e))",
        "ru": "плану не хватает входных данных: части шагов ({steps}) нужно внешнее пополнение (замечаний — {findings})",
        "pt": "faltam entradas ao plano: alguns dos {steps} passo(s) exigem insumo externo ({findings} achado(s))",
        "zh-TW": "計畫缺料：{steps} 步中有需要外部補給的輸入（{findings} 項提示）",
    },
    "plan.review.verdict.blocked": {
        "zh": "计划被阻断：存在结构性错误，补料也无法执行（{steps} 步，{findings} 项提示）",
        "en": "plan is blocked: structural errors make it unexecutable even with more input ({steps} step(s), {findings} finding(s))",
        "ja": "計画は阻害されています：構造的な誤りがあり、入力を補っても実行できません（{steps} ステップ、{findings} 件の指摘）",
        "ko": "계획이 차단되었습니다: 구조적 오류로 입력을 보충해도 실행할 수 없습니다({steps}단계, 지적 {findings}건)",
        "es": "el plan está bloqueado: hay errores estructurales y no se puede ejecutar ni con más entradas ({steps} paso(s), {findings} hallazgo(s))",
        "fr": "le plan est bloqué : des erreurs structurelles le rendent inexécutable même avec plus d'entrées ({steps} étape(s), {findings} constat(s))",
        "de": "Plan ist blockiert: strukturelle Fehler machen ihn selbst mit mehr Eingaben nicht ausführbar ({steps} Schritt(e), {findings} Hinweis(e))",
        "ru": "план заблокирован: структурные ошибки не позволяют выполнить его даже при дополнительных данных (шагов — {steps}, замечаний — {findings})",
        "pt": "o plano está bloqueado: erros estruturais o tornam inexequível mesmo com mais entradas ({steps} passo(s), {findings} achado(s))",
        "zh-TW": "計畫被阻斷：存在結構性錯誤，補料也無法執行（{steps} 步，{findings} 項提示）",
    },
    "plan.review.verdict.risky": {
        "zh": "计划可执行但有风险项，需要人工确认（{steps} 步，{findings} 项提示）",
        "en": "plan is executable but has risky items needing human sign-off ({steps} step(s), {findings} finding(s))",
        "ja": "計画は実行可能ですが、人による確認が必要なリスク項目があります（{steps} ステップ、{findings} 件の指摘）",
        "ko": "계획은 실행 가능하지만 사람의 확인이 필요한 위험 항목이 있습니다({steps}단계, 지적 {findings}건)",
        "es": "el plan es ejecutable pero tiene elementos de riesgo que requieren aprobación humana ({steps} paso(s), {findings} hallazgo(s))",
        "fr": "le plan est exécutable mais comporte des éléments risqués à valider par un humain ({steps} étape(s), {findings} constat(s))",
        "de": "Plan ist ausführbar, enthält aber risikobehaftete Punkte, die eine menschliche Freigabe brauchen ({steps} Schritt(e), {findings} Hinweis(e))",
        "ru": "план выполним, но есть рискованные пункты, требующие подтверждения человеком (шагов — {steps}, замечаний — {findings})",
        "pt": "o plano é executável, mas tem itens de risco que exigem aprovação humana ({steps} passo(s), {findings} achado(s))",
        "zh-TW": "計畫可執行但有風險項，需要人工確認（{steps} 步，{findings} 項提示）",
    },
    "plan.review.finding.too_large": {
        "zh": "计划 {count} 步，超过上限 {limit} 步，未做后续检查",
        "en": "plan has {count} step(s), over the {limit}-step limit; no further checks were run",
        "ja": "計画は {count} ステップで上限 {limit} を超えるため、以降の検査を行いません",
        "ko": "계획이 {count}단계로 상한 {limit}단계를 넘어 이후 검사를 수행하지 않았습니다",
        "es": "el plan tiene {count} paso(s), supera el límite de {limit}; no se hicieron más comprobaciones",
        "fr": "le plan compte {count} étape(s), au-delà de la limite de {limit} ; aucune vérification supplémentaire",
        "de": "der Plan hat {count} Schritt(e) und überschreitet das Limit von {limit}; weitere Prüfungen entfielen",
        "ru": "в плане {count} шагов, это больше предела {limit}; дальнейшие проверки не выполнялись",
        "pt": "o plano tem {count} passo(s), acima do limite de {limit}; nenhuma verificação adicional foi feita",
        "zh-TW": "計畫 {count} 步，超過上限 {limit} 步，未做後續檢查",
    },
    "plan.review.finding.missing_input": {
        "zh": "缺少输入：{artifact}（计划内无产出者，外部供给也未包含）",
        "en": "missing input: {artifact} (no producer in the plan and not in external supply)",
        "ja": "入力不足：{artifact}（計画内に生成元がなく、外部供給にも含まれていません）",
        "ko": "입력 누락: {artifact}(계획 내 생산자가 없고 외부 공급에도 없습니다)",
        "es": "falta la entrada: {artifact} (sin productor en el plan ni en el suministro externo)",
        "fr": "entrée manquante : {artifact} (aucun producteur dans le plan, absent de l'apport externe)",
        "de": "fehlende Eingabe: {artifact} (kein Erzeuger im Plan und nicht in der externen Zulieferung)",
        "ru": "не хватает входных данных: {artifact} (в плане нет производителя и нет во внешнем пополнении)",
        "pt": "entrada ausente: {artifact} (sem produtor no plano e ausente no insumo externo)",
        "zh-TW": "缺少輸入：{artifact}（計畫內無產出者，外部供給也未包含）",
    },
    "plan.review.finding.provided_unknown": {
        "zh": "外部供给未声明：缺料判定按「没有外部供给」处理，可能偏严",
        "en": "external supply is undeclared: missing-input checks assume nothing is supplied and may be strict",
        "ja": "外部供給が未宣言です：入力不足の判定は「外部供給なし」として扱うため、厳しめになる可能性があります",
        "ko": "외부 공급이 선언되지 않았습니다: 입력 누락 판정은 '외부 공급 없음'으로 처리되어 다소 엄격할 수 있습니다",
        "es": "el suministro externo no está declarado: la comprobación asume que no hay aportes y puede ser estricta",
        "fr": "l'apport externe n'est pas déclaré : le contrôle suppose qu'aucun apport n'existe et peut être strict",
        "de": "externe Zulieferung ist nicht deklariert: die Prüfung nimmt an, dass nichts geliefert wird, und kann streng sein",
        "ru": "внешнее пополнение не объявлено: проверка считает, что внешних данных нет, и может быть строгой",
        "pt": "o insumo externo não foi declarado: a verificação assume que nada é fornecido e pode ser rígida",
        "zh-TW": "外部供給未宣告：缺料判定按「沒有外部供給」處理，可能偏嚴",
    },
    "plan.review.finding.self_dependency": {
        "zh": "自依赖：该步骤需要的 {artifact} 由自己产出",
        "en": "self dependency: this step requires {artifact}, which it produces itself",
        "ja": "自己依存：このステップが必要とする {artifact} を自身が生成します",
        "ko": "자기 의존: 이 단계가 필요로 하는 {artifact}를 스스로 생산합니다",
        "es": "autodependencia: este paso requiere {artifact}, que él mismo produce",
        "fr": "autodépendance : cette étape exige {artifact}, qu'elle produit elle-même",
        "de": "Selbstabhängigkeit: dieser Schritt benötigt {artifact}, das er selbst erzeugt",
        "ru": "самозависимость: шаг требует {artifact}, который сам же и производит",
        "pt": "autodependência: este passo exige {artifact}, que ele mesmo produz",
        "zh-TW": "自依賴：該步驟需要的 {artifact} 由自己產出",
    },
    "plan.review.finding.dependency_cycle": {
        "zh": "依赖成环：{cycle}",
        "en": "dependency cycle: {cycle}",
        "ja": "依存関係の循環：{cycle}",
        "ko": "의존성 순환: {cycle}",
        "es": "ciclo de dependencias: {cycle}",
        "fr": "cycle de dépendances : {cycle}",
        "de": "Abhängigkeitszyklus: {cycle}",
        "ru": "цикл зависимостей: {cycle}",
        "pt": "ciclo de dependências: {cycle}",
        "zh-TW": "依賴成環：{cycle}",
    },
    "plan.review.finding.irreversible_step": {
        "zh": "不可逆步骤：执行后无法回滚，需要人工确认",
        "en": "irreversible step: cannot be rolled back once executed; human confirmation required",
        "ja": "不可逆なステップ：実行後に巻き戻せないため、人による確認が必要です",
        "ko": "되돌릴 수 없는 단계: 실행 후 롤백할 수 없어 사람의 확인이 필요합니다",
        "es": "paso irreversible: no se puede revertir tras ejecutarlo; requiere confirmación humana",
        "fr": "étape irréversible : impossible à annuler après exécution ; confirmation humaine requise",
        "de": "irreversibler Schritt: nach der Ausführung nicht rückgängig zu machen; menschliche Freigabe nötig",
        "ru": "необратимый шаг: после выполнения откатить нельзя; требуется подтверждение человека",
        "pt": "passo irreversível: não pode ser revertido após a execução; exige confirmação humana",
        "zh-TW": "不可逆步驟：執行後無法回滾，需要人工確認",
    },
    "plan.review.finding.undeclared_reversibility": {
        "zh": "未声明可逆性：不把它当成可逆步骤，请显式标注 True/False",
        "en": "reversibility undeclared: not treated as reversible; mark True/False explicitly",
        "ja": "可逆性が未宣言です：可逆として扱いません。True/False を明示してください",
        "ko": "가역성이 선언되지 않았습니다: 가역으로 처리하지 않으며 True/False를 명시하세요",
        "es": "reversibilidad no declarada: no se trata como reversible; indica True/False explícitamente",
        "fr": "réversibilité non déclarée : non considérée comme réversible ; indiquez True/False explicitement",
        "de": "Reversibilität nicht deklariert: wird nicht als umkehrbar behandelt; True/False ausdrücklich angeben",
        "ru": "обратимость не объявлена: шаг не считается обратимым; укажите True/False явно",
        "pt": "reversibilidade não declarada: não é tratado como reversível; indique True/False explicitamente",
        "zh-TW": "未宣告可逆性：不把它當成可逆步驟，請顯式標註 True/False",
    },
    "plan.review.finding.over_budget": {
        "zh": "超出预算 {over} 分（总成本 {total} 分，预算 {budget} 分）",
        "en": "over budget by {over} cent(s) (total {total}, budget {budget})",
        "ja": "予算を {over} 分超過（総コスト {total} 分、予算 {budget} 分）",
        "ko": "예산을 {over}분 초과(총비용 {total}분, 예산 {budget}분)",
        "es": "excede el presupuesto en {over} centavo(s) (total {total}, presupuesto {budget})",
        "fr": "dépassement de budget de {over} centime(s) (total {total}, budget {budget})",
        "de": "Budget um {over} Cent überschritten (Gesamt {total}, Budget {budget})",
        "ru": "превышение бюджета на {over} цент(ов) (итого {total}, бюджет {budget})",
        "pt": "excede o orçamento em {over} centavo(s) (total {total}, orçamento {budget})",
        "zh-TW": "超出預算 {over} 分（總成本 {total} 分，預算 {budget} 分）",
    },
    "plan.review.finding.invalid_cost": {
        "zh": "成本为负数（{cost} 分），已排除在总成本之外",
        "en": "negative cost ({cost} cents) excluded from the total",
        "ja": "コストが負の値（{cost} 分）のため、総コストから除外しました",
        "ko": "비용이 음수({cost}분)여서 총비용에서 제외했습니다",
        "es": "coste negativo ({cost} centavos) excluido del total",
        "fr": "coût négatif ({cost} centimes) exclu du total",
        "de": "negativer Kostenwert ({cost} Cent) aus der Summe ausgeschlossen",
        "ru": "отрицательная стоимость ({cost} цент.) исключена из итога",
        "pt": "custo negativo ({cost} centavos) excluído do total",
        "zh-TW": "成本為負數（{cost} 分），已排除在總成本之外",
    },
    "plan.review.finding.unknown_cost": {
        "zh": "成本未声明，未计入总成本；当前总成本不是完整读数",
        "en": "cost undeclared and excluded from the total; the total is not a complete reading",
        "ja": "コストが未宣言のため総コストに含めていません。現在の総コストは完全な値ではありません",
        "ko": "비용이 선언되지 않아 총비용에 포함하지 않았습니다. 현재 총비용은 완전한 값이 아닙니다",
        "es": "coste no declarado y excluido del total; el total no es una lectura completa",
        "fr": "coût non déclaré et exclu du total ; le total n'est pas une lecture complète",
        "de": "Kosten nicht deklariert und aus der Summe ausgeschlossen; die Summe ist kein vollständiger Wert",
        "ru": "стоимость не объявлена и не включена в итог; итог не является полным значением",
        "pt": "custo não declarado e excluído do total; o total não é uma leitura completa",
        "zh-TW": "成本未宣告，未計入總成本；目前總成本不是完整讀數",
    },
    "plan.review.err.invalid": {
        "zh": "计划字段 {field} 的取值或类型不合法",
        "en": "plan field {field} has an invalid value or type",
        "ja": "計画フィールド {field} の値または型が不正です",
        "ko": "계획 필드 {field}의 값 또는 형식이 올바르지 않습니다",
        "es": "el campo {field} del plan tiene un valor o tipo no válido",
        "fr": "le champ {field} du plan a une valeur ou un type invalide",
        "de": "das Planfeld {field} hat einen ungültigen Wert oder Typ",
        "ru": "поле плана {field} имеет недопустимое значение или тип",
        "pt": "o campo {field} do plano tem valor ou tipo inválido",
        "zh-TW": "計畫欄位 {field} 的取值或型別不合法",
    },
}

# ── i18n ─────────────────────────────────────────────────────────

def _tr(msg_key, **kw):
    """取词：``i18n.t`` → 本模块 :data:`MESSAGES` → 英文词条。

    第一个形参叫 ``msg_key`` 而不是 ``key``：调用方 ``kw`` 里一旦出现
    ``key=...``，形参同名会撞出 ``got multiple values for argument 'key'``。
    """
    try:
        from ..i18n import t as _t
        text = _t(msg_key, **kw)
        if text != msg_key:
            return text
    except Exception:                                        # noqa: BLE001
        pass
    item = MESSAGES.get(msg_key) or {}
    lang = ""
    try:
        from ..i18n import current as _current
        lang = _current()
    except Exception:                                        # noqa: BLE001
        lang = ""
    text = item.get(lang) or item.get("en") or item.get("zh") or msg_key
    if kw:
        try:
            return text.format(**kw)
        except (KeyError, IndexError, ValueError):
            return text
    return text


class PlanReviewConfigError(ValueError):
    """参数类型错误（不是业务结论）：``code`` + ``field`` + ``message_key``。"""

    def __init__(self, code, field):
        self.code = code
        self.field = field
        self.message_key = "%s.err.invalid" % _I18N_PREFIX
        self.detail = {"field": field}
        self.message = _tr(self.message_key, **self.detail)
        super().__init__("%s: %s" % (code, self.message))


# ── 输入解析 ─────────────────────────────────────────────────────

_UNSET = object()


def _norm_names(value, field):
    """把 ``requires`` / ``produces`` / ``provided`` 归一为 ``frozenset``。

    ``None`` 视为空集（「没写要求」没有歧义）；字符串被明确拒绝——把
    ``"a.sql"`` 当成字符集合会得到单字符集合，是静默错误而不是便利。
    """
    if value is None:
        return frozenset()
    if isinstance(value, (str, bytes)):
        raise PlanReviewConfigError("e_%s_type" % field, field)
    if not isinstance(value, (set, frozenset, list, tuple)):
        raise PlanReviewConfigError("e_%s_type" % field, field)
    names = set()
    for item in value:
        if not isinstance(item, str):
            raise PlanReviewConfigError("e_%s_item" % field, field)
        names.add(item)
    return frozenset(names)


def _parse_budget(value):
    """``budget``：``None``（不设上限）或非负整数分。"""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise PlanReviewConfigError("e_budget", "budget")
    return value


def _parse_max_steps(value):
    """``max_steps``：正整数；``MAX_STEPS`` 只是默认值，不是硬上限。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise PlanReviewConfigError("e_max_steps", "max_steps")
    return value


def _parse_steps(raw_steps):
    """把原始步骤列表校验并归一为内部结构（顺序即输入顺序）。"""
    if isinstance(raw_steps, (str, bytes)) or not isinstance(
            raw_steps, (list, tuple)):
        raise PlanReviewConfigError("e_steps_type", "steps")
    steps, seen = [], set()
    for pos, raw in enumerate(raw_steps):
        if not isinstance(raw, Mapping):
            raise PlanReviewConfigError("e_step_type", "steps[%d]" % pos)
        sid = raw.get("id")
        if sid is None:
            sid = pos + 1
        elif isinstance(sid, bool) or not isinstance(sid, int) or sid < 1:
            raise PlanReviewConfigError("e_step_id", "steps[%d].id" % pos)
        if sid in seen:
            raise PlanReviewConfigError("e_step_id", "steps[%d].id" % pos)
        seen.add(sid)
        irreversible = raw.get("irreversible")
        if irreversible is not None and not isinstance(irreversible, bool):
            raise PlanReviewConfigError(
                "e_irreversible", "steps[%d].irreversible" % pos)
        est = raw.get("est_cost")
        if est is not None and (isinstance(est, bool) or not isinstance(est, int)):
            raise PlanReviewConfigError(
                "e_est_cost", "steps[%d].est_cost" % pos)
        steps.append({
            "id": sid,
            "requires": _norm_names(raw.get("requires"), "requires"),
            "produces": _norm_names(raw.get("produces"), "produces"),
            "irreversible": irreversible,
            "est_cost": est,
        })
    return steps


# ── finding 组装 ─────────────────────────────────────────────────

def _finding(step_id, code, **kw):
    """固定四字段 + ``message_key``；``detail`` 一律走本地化词条。"""
    msg_key = "%s.finding.%s" % (_I18N_PREFIX, code)
    return {
        "step_id": step_id,
        "code": code,
        "detail": _tr(msg_key, **kw),
        "severity": _SEVERITY[code],
        "message_key": msg_key,
    }


def _check_inputs(steps, provided, provided_declared):
    """缺料判定：``requires`` 无内部产出者、也不在 ``provided`` 里。"""
    findings = []
    if not provided_declared:
        findings.append(_finding(0, F_PROVIDED_UNKNOWN))
    produced = set()
    for step in steps:
        produced |= step["produces"]
    for step in steps:
        missing = step["requires"] - produced - provided
        for artifact in sorted(missing):
            findings.append(_finding(step["id"], F_MISSING_INPUT,
                                     artifact=artifact))
    return findings


def _check_reversibility(steps):
    """``True`` 报不可逆；``None`` 报未声明；``False`` 明确可逆，不报。"""
    findings = []
    for step in steps:
        if step["irreversible"] is True:
            findings.append(_finding(step["id"], F_IRREVERSIBLE_STEP))
        elif step["irreversible"] is None:
            findings.append(_finding(step["id"], F_UNDECLARED_REVERSIBILITY))
    return findings


def _check_costs(steps, budget):
    """整数分求和；返回 ``(findings, total, over_by, unknown)``。"""
    findings, total, unknown = [], 0, False
    for step in steps:
        cost = step["est_cost"]
        if cost is None:
            unknown = True
            findings.append(_finding(step["id"], F_UNKNOWN_COST))
        elif cost < 0:
            findings.append(_finding(step["id"], F_INVALID_COST, cost=cost))
        else:
            total += cost
    over = 0
    if budget is not None and total > budget:
        over = total - budget
        findings.append(_finding(0, F_OVER_BUDGET, total=total,
                                 budget=budget, over=over))
    return findings, total, over, unknown


def _canonical(body):
    """把环旋转到「最小 step_id 在首位」，保证跨哈希种子的确定性。"""
    best = None
    for pos in range(len(body)):
        rotated = body[pos:] + body[:pos]
        if best is None or rotated < best:
            best = rotated
    return best


def _find_cycles(adj, ids):
    """DFS 枚举依赖环（不含自环），去重后按（长度, 序列）稳定排序。

    ``ids`` 是升序 step_id 列表；邻接表也升序，因此结果只与图本身有关。
    ``MAX_CYCLES`` 是列出条数上限：触顶只表示「未列全」，不影响 ``BLOCKED``。
    """
    ordered = {node: tuple(sorted(adj.get(node, ()))) for node in ids}
    found = {}
    for start in ids:
        path, index, explored = [start], {start: 0}, {start}
        stack = [(start, 0)]
        while stack and len(found) < MAX_CYCLES:
            node, cursor = stack[-1]
            neighbours = ordered[node]
            if cursor >= len(neighbours):
                stack.pop()
                index.pop(node, None)
                path.pop()
                continue
            stack[-1] = (node, cursor + 1)
            nxt = neighbours[cursor]
            if nxt in index:
                cycle = _canonical(path[index[nxt]:])
                found.setdefault(tuple(cycle), cycle)
                continue
            if nxt in explored or nxt < start:
                continue
            explored.add(nxt)
            index[nxt] = len(path)
            path.append(nxt)
            stack.append((nxt, 0))
    return sorted(found.values(), key=lambda item: (len(item), tuple(item)))


def _check_cycles(steps):
    """自依赖单独报；其余环给出首尾相接的具体 step_id 序列。"""
    findings, producers = [], {}
    for step in steps:
        for artifact in step["produces"]:
            producers.setdefault(artifact, set()).add(step["id"])
    adj = {}
    for step in steps:
        sid = step["id"]
        for artifact in sorted(step["requires"]):
            for pid in sorted(producers.get(artifact, ())):
                if pid == sid:
                    findings.append(_finding(sid, F_SELF_DEPENDENCY,
                                             artifact=artifact))
                else:
                    adj.setdefault(sid, set()).add(pid)
    if not adj:
        return findings
    ids = sorted(step["id"] for step in steps)
    for cycle in _find_cycles(adj, ids):
        closed = list(cycle) + [cycle[0]]
        item = _finding(cycle[0], F_DEPENDENCY_CYCLE,
                        cycle=" -> ".join(str(x) for x in closed))
        item["cycle"] = closed
        findings.append(item)
    return findings


# ── 结论与信封 ───────────────────────────────────────────────────

def _verdict(codes):
    """固定优先级取证：BLOCKED > NEEDS_INPUT > RISKY > READY。

    入参 ``codes`` 是**已聚合的 finding code 集合**（``set`` / ``frozenset``），
    不是 findings 列表；函数只做三次集合求交，不遍历、不排序、不读下标，
    因此同一组 code 无论以何种顺序构造，返回值都相同（见单测
    ``test_verdict_is_order_independent``）。
    """
    if codes & _BLOCKING_CODES:
        return BLOCKED
    if codes & _INPUT_CODES:
        return NEEDS_INPUT
    if codes & _RISK_CODES:
        return RISKY
    return READY


def _budget_state(budget, over_by, unknown_cost):
    """返回 ``(budget_verdict, over_by)``；``indeterminate`` 时差额为 ``None``。

    规则见模块 docstring：成本不全且已知小计未超预算 → ``indeterminate``，
    **不把「不知道」写成「没超」**；已知小计已超时结论仍是 ``over``，因为
    非负成本只会让总额更大。

    返回的两个值恒一致：``over`` ⟺ 差额为正整数；``within`` / ``unlimited``
    → ``0``；``indeterminate`` → ``None``（不是 ``0``）。
    """
    if budget is None:
        return BUDGET_UNLIMITED, 0
    if over_by > 0:
        return BUDGET_OVER, over_by
    if unknown_cost:
        return BUDGET_INDETERMINATE, None
    return BUDGET_WITHIN, 0


def _result(verdict, findings, total_cost, budget, over_by, step_count,
            cost_complete, budget_verdict):
    """固定字段的结果信封；findings 顺序稳定（step_id, code, detail）。"""
    ordered = sorted(findings, key=lambda item: (item["step_id"],
                                                 item["code"],
                                                 item["detail"]))
    msg_key = "%s.verdict.%s" % (_I18N_PREFIX, verdict.lower())
    return {
        "verdict": verdict,
        "findings": ordered,
        "finding_count": len(ordered),
        "codes": sorted({item["code"] for item in ordered}),
        "step_count": step_count,
        "total_cost": total_cost,
        "budget": budget,
        "budget_verdict": budget_verdict,
        "over_by": over_by,
        "cost_complete": cost_complete,
        "message_key": msg_key,
        "message": _tr(msg_key, steps=step_count,
                       findings=len(ordered)),
    }


def _resolve(plan, steps, provided, budget):
    """解析三种入口形态：显式 ``steps=`` / 映射计划 / 裸步骤序列。"""
    if steps is not None:
        return (steps,
                None if provided is _UNSET else provided,
                None if budget is _UNSET else budget)
    if isinstance(plan, Mapping):
        return (plan.get("steps"),
                plan.get("provided") if provided is _UNSET else provided,
                plan.get("budget") if budget is _UNSET else budget)
    if isinstance(plan, (list, tuple)):
        return (plan,
                None if provided is _UNSET else provided,
                None if budget is _UNSET else budget)
    raise PlanReviewConfigError("e_plan_type", "plan")


# ── 公开入口 ─────────────────────────────────────────────────────

def review_plan(plan=None, *, steps=None, provided=_UNSET, budget=_UNSET,
                max_steps=MAX_STEPS):
    """对一张计划做开工前体检，返回四态结论与逐项 findings。

    参数
    ----
    plan
        计划本身，支持三种形态：

        * 映射：``{"steps": [...], "provided": frozenset({...}), "budget": 1000}``；
        * 裸步骤序列：``[{...}, {...}]``（无外部供给声明、无预算上限）；
        * ``None`` 且 ``steps=`` 显式给出（等价于裸序列）。

    steps
        步骤列表，优先级高于 ``plan`` 内的 ``steps``。每个步骤是映射：

        * ``id``：可选，正整数且全计划唯一；缺省按位置取 ``1..n``；
        * ``requires``：前置产物名集合，缺省空；
        * ``produces``：产出产物名集合，缺省空；
        * ``irreversible``：``True`` / ``False`` / ``None``（缺省 ``None``）；
        * ``est_cost``：非负整数（单位：分），缺省 ``None``。

    provided
        外部已供给的产物名集合。**未传**或传 ``None`` 表示「未声明」，
        会额外产出计划级 ``provided_unknown``；传 ``frozenset()`` 表示
        「明确没有任何外部供给」，不产出该条。二者判定结果可能相同，
        但语义不同，调用方不应混用。

    budget
        预算上限（整数分）；``None`` 表示不设上限。

    max_steps
        步数上限，**默认 200（未标定，调用方应按任务规模覆盖）**。该默认值
        无评测支撑，只是「再大的人工计划已很难逐条核对」的工程判断；调用方
        覆盖它是**合法且被鼓励的**，本模块不为 200 背书。必须是正整数。

    返回
    ----
    ``dict``，固定字段：``verdict`` / ``findings`` / ``finding_count`` /
    ``codes`` / ``step_count`` / ``total_cost`` / ``budget`` /
    ``budget_verdict`` / ``over_by`` / ``cost_complete`` / ``message_key`` /
    ``message``。每条 finding 含 ``step_id`` / ``code`` / ``detail`` /
    ``severity`` / ``message_key``；环 finding 另带 ``cycle``
    （首尾相接的 step_id 列表）。

    ``cost_complete=False`` 表示至少有一个步骤没声明成本，此时
    ``total_cost`` 只是**已声明部分的合计**，不是完整读数。预算比对结论
    另见 ``budget_verdict``：成本不全且已知小计未超预算时为
    ``"indeterminate"`` 且 ``over_by=None``——不会把「不知道总成本」写成
    「没超预算」。

    ``step_count > max_steps`` 时短路：只产 ``too_large``，不再解析步骤，
    因此 ``total_cost=0``、``cost_complete=False``、``budget_verdict`` 为
    ``"unlimited"``（无预算）或 ``"indeterminate"``（有预算，但未做成本比对）。

    异常
    ----
    只有计划结构/类型不合法抛 :class:`PlanReviewConfigError`；
    缺料、成环、不可逆、超预算等业务结论一律是数据。
    """
    raw_steps, raw_provided, raw_budget = _resolve(
        plan, steps, provided, budget)
    if isinstance(raw_steps, (str, bytes)) or not isinstance(
            raw_steps, (list, tuple)):
        raise PlanReviewConfigError("e_steps_type", "steps")
    parsed_budget = _parse_budget(raw_budget)
    limit = _parse_max_steps(max_steps)
    provided_declared = raw_provided is not None
    external = _norm_names(raw_provided, "provided")

    total_steps = len(raw_steps)
    if total_steps > limit:
        oversized = _finding(0, F_TOO_LARGE, count=total_steps,
                             limit=limit)
        short_circuit = (BUDGET_INDETERMINATE if parsed_budget is not None
                         else BUDGET_UNLIMITED)
        return _result(BLOCKED, [oversized], 0, parsed_budget,
                       0 if short_circuit == BUDGET_UNLIMITED else None,
                       total_steps, False, short_circuit)

    parsed = _parse_steps(raw_steps)
    findings = []
    findings += _check_inputs(parsed, external, provided_declared)
    findings += _check_reversibility(parsed)
    cost_findings, total_cost, over_by, unknown_cost = _check_costs(
        parsed, parsed_budget)
    findings += cost_findings
    findings += _check_cycles(parsed)
    budget_verdict, over_by = _budget_state(
        parsed_budget, over_by, unknown_cost)
    verdict = _verdict({item["code"] for item in findings})
    return _result(verdict, findings, total_cost, parsed_budget, over_by,
                   total_steps, not unknown_cost, budget_verdict)

