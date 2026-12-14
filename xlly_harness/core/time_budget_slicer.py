# -*- coding: utf-8 -*-
"""时间预算切片器：把一次任务的总时间预算切成子节点份额，并回收余量。

为什么需要
----------
一次任务的总时限（比如 120 秒）要在若干子节点之间分配，三个问题必须同时回答：
每个节点分到多少、某个节点提前结束的余量能不能给后面的节点、超时的节点会不会把
余额算成负数。三条都属于「预算分配」而不是「预算记账」：``core/budget_guard.py``
看的是「已经花了多少」，本模块看的是「一开始怎么切、跑起来怎么动」。

份额怎么切（可逐条复算）
------------------------
1. **整秒为最小单位**。总预算的小数部分不做四舍五入（模块内**没有** ``round``
   调用），直接计入 ``reserve``，并与各节点份额一起满足
   ``sum(shares) + reserve == total``（以 :class:`fractions.Fraction` 精确比较）。
2. **先兑现最小保底，再按权重分剩余额度**。若 ``sum(min_floor) > total``，
   **整体拒绝**并给出 ``required`` / ``available``；绝不「按比例压缩保底」。
   保底之后的剩余额度按权重切：``ideal_i = 剩余额度 * w_i / sum(w)``，
   向下取整后把余数个 1 秒按「小数部分大者优先、同分按声明顺序」逐个 +1。
   选这个顺序而不是「先按总预算切、再把低于保底的节点抬上来」，是因为后者
   要把差额从别的节点身上再扣一次，复算链变长；保底池先行一步就能逐条复算：
   ``share_i = floor_i + base_i + (0 或 1)``。
3. 余数补完仍有剩余（数学上不会发生，代码仍如实处理）或总预算有小数部分时，
   剩余全部进 ``reserve`` 并原样返回，不藏、不丢。

三种状态必须分开（第 6 条硬约束）
---------------------------------
``unallocated``（未分配，``share`` 为 ``None``）、``allocated_zero``（已分配为
0，``share == 0``）、``exhausted``（已耗尽，``share > 0`` 且余额为 0）是三个
不同的字符串常量；另有 ``allocated``（还有余额）与 ``reclaimed``（已回收）。
禁止用 ``None`` / ``0`` / ``False`` 互相冒充：``share_of`` 的 ``None`` 只表示
「不在计划里」，``0`` 只表示「计划里、份额为 0」。

``reclaimed`` 与 ``exhausted`` **必须分开**：一个分了 5s、只用 2s 就被提前收回
的节点，账面 ``remaining`` 也是 0，但它不是「把时间用完了」（预算不够），而是
「任务提前结束、预算可以再分配」。两者 ``remaining`` 都是 0，所以区分**不能**
靠 ``remaining`` 反推，只能看显式标记：``NodeState.reclaimed`` /
``SlicerDecision.reclaimed`` 为 ``True`` 即回收态，``_status`` 也优先给出
``reclaimed``。同理，``share`` 为 ``None`` 的节点被 ``consume`` / ``reclaim`` /
``grant`` 时一律返回 ``node_unallocated``，**不当成 0 份额**处理——否则
``overrun=请求量`` + ``remaining=0`` 会被监控读成「已耗尽」，把「根本没分配」
伪装成「预算用完了」。

余量回收、超时夹零与记账守恒
----------------------------
``reclaim(node_id, unused_seconds)`` 把节点未用完的时间还给池子；同一节点只允许
回收一次，重复回收返回 ``already_reclaimed``（不能一秒钟被还两次）。回收要求
**声明量等于账面余额**，不一致返回 ``reclaim_mismatch``（带 ``declared`` /
``expected``），不替调用方猜——否则池子里会凭空多出或少掉时间。
``consume(node_id, seconds)`` 超过份额时返回 ``overrun``，余额夹到 0，
``remaining`` 永不为负。``grant(node_id, seconds)`` 把池子里的余量拨给后续节点。
任何时刻（计划未被拒绝时）都满足
``pool + sum(remaining) + sum(spent) == total``，``snapshot()`` 的
``accounts_balanced`` 就是这条恒等式的布尔读数。

决策是数据，不拿异常表达业务结论
--------------------------------
「预算不够」「节点已回收」「池子不够」都是正常业务结论，返回带稳定 ``code`` 的
:class:`SlicerDecision`，不抛异常。只有参数非法（负数、布尔、NaN/无穷、
``"5"`` 这类可强转字符串）才抛结构化的 :class:`TimeBudgetConfigError`，
错误对象自带 ``field`` / ``reason`` 字段。

时间由调用方传入
----------------
模块**不 import time**，所有计时都以「已用时秒数」为参数，便于测试重放同一序列；
也不做 ``os.name`` / ``sys.platform`` / ``platform.system`` 分支。

多语言（词条块随交付，不改既有 i18n 文件）
------------------------------------------
本模块只产出稳定 key（``time_budget.<operation>.<code>``）与翻译块
:data:`MESSAGE_TEXTS`（10 个预设语种，占位符跨语种一致）。按本任务的硬约束
「只新建两个文件、不改任何既有文件」，词条块**暂存在本模块内**，集成方把它
整块搬进 ``xlly_harness/i18n.py`` 与 ``i18n_data/*.py`` 即可，无需改调用点。
取词函数 :func:`render_message` 的第一个形参是**位置-only**的（``/``），
所以调用方可以安全地用 ``key=`` / ``code=`` 这类关键字传格式化参数，
不会再撞出 ``TypeError: got multiple values for argument 'key'``。

预算
----
本文件受 ``tests/code_budget_test.py`` 的「单文件 ≤1200 行、单函数 ≤120 行」
约束；新增逻辑请另起函数，不要靠删注释或压空行腾额度。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from fractions import Fraction
from types import MappingProxyType
from typing import Any, Dict, Mapping, Optional, Tuple

__all__ = [
    "SUPPORTED_LANGS",
    "DEFAULT_LANG",
    "MESSAGE_TEXTS",
    "STATE_UNALLOCATED",
    "STATE_ALLOCATED_ZERO",
    "STATE_ALLOCATED",
    "STATE_EXHAUSTED",
    "STATE_RECLAIMED",
    "STATES",
    "CODE_OK",
    "CODE_FLOOR_EXCEEDS",
    "CODE_OVERRUN",
    "CODE_NODE_UNALLOCATED",
    "CODE_NODE_RECLAIMED",
    "CODE_PLAN_REJECTED",
    "CODE_ALREADY_RECLAIMED",
    "CODE_RECLAIM_MISMATCH",
    "CODE_POOL_INSUFFICIENT",
    "TimeBudgetConfigError",
    "NodeSpec",
    "SlicePlan",
    "NodeState",
    "SlicerDecision",
    "TimeBudgetSlicer",
    "message_key_for",
    "render_message",
]

#: 节点状态（稳定字符串，直接进 ``NodeState.status`` / 决策的 ``status`` 字段）。
STATE_UNALLOCATED = "unallocated"
STATE_ALLOCATED_ZERO = "allocated_zero"
STATE_ALLOCATED = "allocated"
STATE_EXHAUSTED = "exhausted"
STATE_RECLAIMED = "reclaimed"
STATES = (STATE_UNALLOCATED, STATE_ALLOCATED_ZERO, STATE_ALLOCATED,
          STATE_EXHAUSTED, STATE_RECLAIMED)

#: 决策码（稳定字段，调用方按码做动作，不解析文本）。
CODE_OK = "ok"
CODE_FLOOR_EXCEEDS = "floor_exceeds_budget"
CODE_OVERRUN = "overrun"
CODE_NODE_UNALLOCATED = "node_unallocated"
CODE_NODE_RECLAIMED = "node_reclaimed"
CODE_PLAN_REJECTED = "plan_rejected"
CODE_ALREADY_RECLAIMED = "already_reclaimed"
CODE_RECLAIM_MISMATCH = "reclaim_mismatch"
CODE_POOL_INSUFFICIENT = "pool_insufficient"

#: 预设语种；与 ``xlly_harness.i18n.LANGS`` 保持一致。
SUPPORTED_LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")
DEFAULT_LANG = "zh"

#: 词条块：key -> {语种: 文案}。占位符跨语种必须完全一致（测试逐 key 校验）。
MESSAGE_TEXTS: Dict[str, Dict[str, str]] = {
    "time_budget.plan.ok": {
        "zh": "已切分 {nodes} 个节点：总额 {total}s，预留 {reserve}s",
        "en": "Split {nodes} node(s): total {total}s, reserve {reserve}s",
        "ja": "{nodes} 個のノードに分割しました：合計 {total}s、予備 {reserve}s",
        "ko": "노드 {nodes}개로 분할했습니다: 합계 {total}s, 예비 {reserve}s",
        "es": "Se dividieron {nodes} nodo(s): total {total}s, reserva {reserve}s",
        "fr": "{nodes} nœud(s) réparti(s) : total {total}s, réserve {reserve}s",
        "de": "{nodes} Knoten aufgeteilt: gesamt {total}s, Reserve {reserve}s",
        "ru": "Разделено узлов: {nodes}; всего {total}s, резерв {reserve}s",
        "pt": "Dividido em {nodes} nó(s): total {total}s, reserva {reserve}s",
        "zh-TW": "已切分 {nodes} 個節點：總額 {total}s，預留 {reserve}s",
    },
    "time_budget.plan.floor_exceeds_budget": {
        "zh": "最小保底合计 {required}s 超过总预算 {available}s，整体拒绝（不压缩保底）",
        "en": "Minimum floors total {required}s and exceed the budget {available}s; rejected as a whole (floors are never compressed)",
        "ja": "最低保証の合計 {required}s が総予算 {available}s を超えるため、全体を拒否しました（保証は圧縮しません）",
        "ko": "최소 보장 합계 {required}s가 총 예산 {available}s를 초과하여 전체를 거부했습니다(보장은 압축하지 않음)",
        "es": "La suma de mínimos {required}s supera el presupuesto {available}s; se rechaza todo (los mínimos no se comprimen)",
        "fr": "Le total des minimums {required}s dépasse le budget {available}s ; rejet global (les minimums ne sont pas compressés)",
        "de": "Die Mindestgarantien summieren sich auf {required}s und überschreiten das Budget {available}s; insgesamt abgelehnt (Garantien werden nicht gekürzt)",
        "ru": "Сумма минимумов {required}s превышает бюджет {available}s; отклонено целиком (минимумы не сжимаются)",
        "pt": "A soma dos mínimos {required}s excede o orçamento {available}s; rejeitado por inteiro (os mínimos não são comprimidos)",
        "zh-TW": "最小保底合計 {required}s 超過總預算 {available}s，整體拒絕（不壓縮保底）",
    },
    "time_budget.consume.ok": {
        "zh": "节点 {node} 消耗 {consumed}s，剩余 {remaining}s",
        "en": "Node {node} consumed {consumed}s; {remaining}s left",
        "ja": "ノード {node} は {consumed}s 消費、残り {remaining}s",
        "ko": "노드 {node}에서 {consumed}s 사용, 남은 {remaining}s",
        "es": "El nodo {node} consumió {consumed}s; quedan {remaining}s",
        "fr": "Le nœud {node} a consommé {consumed}s ; reste {remaining}s",
        "de": "Knoten {node} hat {consumed}s verbraucht; {remaining}s übrig",
        "ru": "Узел {node} израсходовал {consumed}s; осталось {remaining}s",
        "pt": "O nó {node} consumiu {consumed}s; restam {remaining}s",
        "zh-TW": "節點 {node} 消耗 {consumed}s，剩餘 {remaining}s",
    },
    "time_budget.consume.overrun": {
        "zh": "节点 {node} 申请 {requested}s 超出份额，仅消耗 {consumed}s，超支 {overrun}s，余额已夹到 0",
        "en": "Node {node} requested {requested}s beyond its share; consumed only {consumed}s, overrun {overrun}s, balance clamped to 0",
        "ja": "ノード {node} の要求 {requested}s は割当を超過。消費は {consumed}s のみ、超過 {overrun}s、残高は 0 に固定",
        "ko": "노드 {node}의 요청 {requested}s가 할당량을 초과했습니다. {consumed}s만 소비, 초과 {overrun}s, 잔액은 0으로 고정",
        "es": "El nodo {node} pidió {requested}s por encima de su cuota; solo se consumieron {consumed}s, exceso {overrun}s, saldo fijado en 0",
        "fr": "Le nœud {node} a demandé {requested}s au-delà de sa part ; seuls {consumed}s consommés, dépassement {overrun}s, solde ramené à 0",
        "de": "Knoten {node} forderte {requested}s über seinem Anteil; nur {consumed}s verbraucht, Überschreitung {overrun}s, Saldo auf 0",
        "ru": "Узел {node} запросил {requested}s сверх доли; израсходовано только {consumed}s, перерасход {overrun}s, остаток 0",
        "pt": "O nó {node} pediu {requested}s além da cota; apenas {consumed}s consumidos, excesso {overrun}s, saldo fixado em 0",
        "zh-TW": "節點 {node} 申請 {requested}s 超出份額，僅消耗 {consumed}s，超支 {overrun}s，餘額已夾到 0",
    },
    "time_budget.consume.node_unallocated": {
        "zh": "节点 {node} 尚未分配，不能消耗时间",
        "en": "Node {node} is not allocated yet; it cannot consume time",
        "ja": "ノード {node} は未割当のため、時間を消費できません",
        "ko": "노드 {node}는 아직 할당되지 않아 시간을 소비할 수 없습니다",
        "es": "El nodo {node} aún no está asignado; no puede consumir tiempo",
        "fr": "Le nœud {node} n’est pas encore alloué ; il ne peut pas consommer de temps",
        "de": "Knoten {node} ist noch nicht zugewiesen und kann keine Zeit verbrauchen",
        "ru": "Узел {node} ещё не распределён и не может расходовать время",
        "pt": "O nó {node} ainda não foi alocado; não pode consumir tempo",
        "zh-TW": "節點 {node} 尚未分配，不能消耗時間",
    },
    "time_budget.consume.node_reclaimed": {
        "zh": "节点 {node} 已回收，不能再消耗时间",
        "en": "Node {node} has been reclaimed and cannot consume time any more",
        "ja": "ノード {node} は回収済みのため、これ以上時間を消費できません",
        "ko": "노드 {node}는 이미 회수되어 더 이상 시간을 소비할 수 없습니다",
        "es": "El nodo {node} ya fue recuperado y no puede consumir más tiempo",
        "fr": "Le nœud {node} a déjà été récupéré et ne peut plus consommer de temps",
        "de": "Knoten {node} wurde bereits zurückgeholt und kann keine Zeit mehr verbrauchen",
        "ru": "Узел {node} уже возвращён и больше не может расходовать время",
        "pt": "O nó {node} já foi recuperado e não pode mais consumir tempo",
        "zh-TW": "節點 {node} 已回收，不能再消耗時間",
    },
    "time_budget.consume.plan_rejected": {
        "zh": "切分计划已被拒绝（{plan_code}），节点 {node} 没有可用份额",
        "en": "The slice plan was rejected ({plan_code}); node {node} has no usable share",
        "ja": "分割計画は拒否されました（{plan_code}）。ノード {node} に利用可能な割当はありません",
        "ko": "분할 계획이 거부되었습니다({plan_code}). 노드 {node}에 사용 가능한 할당이 없습니다",
        "es": "El plan de reparto fue rechazado ({plan_code}); el nodo {node} no tiene cuota utilizable",
        "fr": "Le plan de répartition a été rejeté ({plan_code}) ; le nœud {node} n’a aucune part utilisable",
        "de": "Der Aufteilungsplan wurde abgelehnt ({plan_code}); Knoten {node} hat keinen nutzbaren Anteil",
        "ru": "План разбиения отклонён ({plan_code}); у узла {node} нет доступной доли",
        "pt": "O plano de divisão foi rejeitado ({plan_code}); o nó {node} não tem cota utilizável",
        "zh-TW": "切分計畫已被拒絕（{plan_code}），節點 {node} 沒有可用份額",
    },
    "time_budget.reclaim.ok": {
        "zh": "节点 {node} 归还 {reclaimed}s，池中共 {pool}s",
        "en": "Node {node} returned {reclaimed}s; the pool now holds {pool}s",
        "ja": "ノード {node} が {reclaimed}s を返却、プールは合計 {pool}s",
        "ko": "노드 {node}가 {reclaimed}s를 반납, 풀에 {pool}s",
        "es": "El nodo {node} devolvió {reclaimed}s; el fondo tiene {pool}s",
        "fr": "Le nœud {node} a rendu {reclaimed}s ; le pool contient {pool}s",
        "de": "Knoten {node} gab {reclaimed}s zurück; im Pool sind nun {pool}s",
        "ru": "Узел {node} вернул {reclaimed}s; в пуле теперь {pool}s",
        "pt": "O nó {node} devolveu {reclaimed}s; o fundo agora tem {pool}s",
        "zh-TW": "節點 {node} 歸還 {reclaimed}s，池中共 {pool}s",
    },
    "time_budget.reclaim.already_reclaimed": {
        "zh": "节点 {node} 已经回收过，同一秒不能重复归还",
        "en": "Node {node} was already reclaimed; the same seconds cannot be returned twice",
        "ja": "ノード {node} は回収済みです。同じ秒を二重に返却できません",
        "ko": "노드 {node}는 이미 회수되었습니다. 같은 시간을 두 번 반납할 수 없습니다",
        "es": "El nodo {node} ya fue recuperado; los mismos segundos no pueden devolverse dos veces",
        "fr": "Le nœud {node} a déjà été récupéré ; les mêmes secondes ne peuvent pas être rendues deux fois",
        "de": "Knoten {node} wurde bereits zurückgeholt; dieselben Sekunden dürfen nicht doppelt zurückgegeben werden",
        "ru": "Узел {node} уже возвращён; одни и те же секунды нельзя вернуть дважды",
        "pt": "O nó {node} já foi recuperado; os mesmos segundos não podem ser devolvidos duas vezes",
        "zh-TW": "節點 {node} 已經回收過，同一秒不能重複歸還",
    },
    "time_budget.reclaim.reclaim_mismatch": {
        "zh": "节点 {node} 声明未用 {declared}s，但账面剩余 {expected}s；请按账面余额结清",
        "en": "Node {node} declared {declared}s unused, but its balance is {expected}s; settle against the recorded balance",
        "ja": "ノード {node} の申告は未使用 {declared}s ですが、帳簿上の残りは {expected}s です。帳簿残高で精算してください",
        "ko": "노드 {node}의 신고는 미사용 {declared}s이지만 장부상 남은 양은 {expected}s입니다. 장부 잔액으로 정산하세요",
        "es": "El nodo {node} declaró {declared}s sin usar, pero su saldo es {expected}s; liquide según el saldo registrado",
        "fr": "Le nœud {node} déclare {declared}s inutilisés, mais son solde est {expected}s ; réglez selon le solde enregistré",
        "de": "Knoten {node} meldet {declared}s ungenutzt, sein Saldo ist aber {expected}s; bitte nach dem gebuchten Saldo abrechnen",
        "ru": "Узел {node} заявил {declared}s неиспользованными, но на балансе {expected}s; закрывайте по учтённому остатку",
        "pt": "O nó {node} declarou {declared}s não usados, mas o saldo é {expected}s; liquide pelo saldo registrado",
        "zh-TW": "節點 {node} 聲明未用 {declared}s，但帳面剩餘 {expected}s；請按帳面餘額結清",
    },
    "time_budget.reclaim.node_unallocated": {
        "zh": "节点 {node} 尚未分配，没有可回收的余量",
        "en": "Node {node} is not allocated, so there is nothing to reclaim",
        "ja": "ノード {node} は未割当のため、回収できる余りはありません",
        "ko": "노드 {node}는 할당되지 않아 회수할 잔량이 없습니다",
        "es": "El nodo {node} no está asignado, así que no hay sobrante que recuperar",
        "fr": "Le nœud {node} n’est pas alloué : rien à récupérer",
        "de": "Knoten {node} ist nicht zugewiesen; es gibt keinen Rest zurückzuholen",
        "ru": "Узел {node} не распределён, возвращать нечего",
        "pt": "O nó {node} não está alocado; não há sobra a recuperar",
        "zh-TW": "節點 {node} 尚未分配，沒有可回收的餘量",
    },
    "time_budget.reclaim.plan_rejected": {
        "zh": "切分计划已被拒绝（{plan_code}），节点 {node} 没有可回收的余量",
        "en": "The slice plan was rejected ({plan_code}); node {node} has nothing to reclaim",
        "ja": "分割計画は拒否されました（{plan_code}）。ノード {node} に回収できる余りはありません",
        "ko": "분할 계획이 거부되었습니다({plan_code}). 노드 {node}에 회수할 잔량이 없습니다",
        "es": "El plan de reparto fue rechazado ({plan_code}); el nodo {node} no tiene sobrante que recuperar",
        "fr": "Le plan de répartition a été rejeté ({plan_code}) ; le nœud {node} n’a rien à récupérer",
        "de": "Der Aufteilungsplan wurde abgelehnt ({plan_code}); Knoten {node} hat nichts zurückzuholen",
        "ru": "План разбиения отклонён ({plan_code}); у узла {node} нечего возвращать",
        "pt": "O plano de divisão foi rejeitado ({plan_code}); o nó {node} não tem sobra a recuperar",
        "zh-TW": "切分計畫已被拒絕（{plan_code}），節點 {node} 沒有可回收的餘量",
    },
    "time_budget.grant.ok": {
        "zh": "节点 {node} 从池中领取 {granted}s，剩余 {remaining}s，池中还剩 {pool}s",
        "en": "Node {node} took {granted}s from the pool; {remaining}s available, {pool}s left in the pool",
        "ja": "ノード {node} がプールから {granted}s を取得、残り {remaining}s、プール残り {pool}s",
        "ko": "노드 {node}가 풀에서 {granted}s를 받았습니다. 남은 {remaining}s, 풀 잔량 {pool}s",
        "es": "El nodo {node} tomó {granted}s del fondo; quedan {remaining}s y {pool}s en el fondo",
        "fr": "Le nœud {node} a pris {granted}s dans le pool ; reste {remaining}s, pool {pool}s",
        "de": "Knoten {node} nahm {granted}s aus dem Pool; {remaining}s verfügbar, {pool}s im Pool",
        "ru": "Узел {node} взял {granted}s из пула; доступно {remaining}s, в пуле осталось {pool}s",
        "pt": "O nó {node} retirou {granted}s do fundo; restam {remaining}s e {pool}s no fundo",
        "zh-TW": "節點 {node} 從池中領取 {granted}s，剩餘 {remaining}s，池中還剩 {pool}s",
    },
    "time_budget.grant.pool_insufficient": {
        "zh": "节点 {node} 申请 {requested}s，池中只有 {available}s",
        "en": "Node {node} requested {requested}s, but the pool holds only {available}s",
        "ja": "ノード {node} の要求は {requested}s ですが、プールには {available}s しかありません",
        "ko": "노드 {node}의 요청은 {requested}s이지만 풀에는 {available}s뿐입니다",
        "es": "El nodo {node} pidió {requested}s, pero el fondo solo tiene {available}s",
        "fr": "Le nœud {node} demande {requested}s, mais le pool ne contient que {available}s",
        "de": "Knoten {node} fordert {requested}s, im Pool sind aber nur {available}s",
        "ru": "Узел {node} запросил {requested}s, но в пуле только {available}s",
        "pt": "O nó {node} pediu {requested}s, mas o fundo tem apenas {available}s",
        "zh-TW": "節點 {node} 申請 {requested}s，池中只有 {available}s",
    },
    "time_budget.grant.node_unallocated": {
        "zh": "节点 {node} 尚未分配，不能领取余量",
        "en": "Node {node} is not allocated and cannot take a grant",
        "ja": "ノード {node} は未割当のため、余りを受け取れません",
        "ko": "노드 {node}는 할당되지 않아 잔량을 받을 수 없습니다",
        "es": "El nodo {node} no está asignado y no puede recibir una concesión",
        "fr": "Le nœud {node} n’est pas alloué et ne peut pas recevoir d’attribution",
        "de": "Knoten {node} ist nicht zugewiesen und kann keine Zuteilung erhalten",
        "ru": "Узел {node} не распределён и не может получить надел",
        "pt": "O nó {node} não está alocado e não pode receber concessão",
        "zh-TW": "節點 {node} 尚未分配，不能領取餘量",
    },
    "time_budget.grant.node_reclaimed": {
        "zh": "节点 {node} 已回收，不能再领取余量",
        "en": "Node {node} has been reclaimed and cannot take a grant",
        "ja": "ノード {node} は回収済みのため、余りを受け取れません",
        "ko": "노드 {node}는 이미 회수되어 잔량을 받을 수 없습니다",
        "es": "El nodo {node} ya fue recuperado y no puede recibir una concesión",
        "fr": "Le nœud {node} a été récupéré et ne peut pas recevoir d’attribution",
        "de": "Knoten {node} wurde zurückgeholt und kann keine Zuteilung erhalten",
        "ru": "Узел {node} уже возвращён и не может получить надел",
        "pt": "O nó {node} já foi recuperado e não pode receber concessão",
        "zh-TW": "節點 {node} 已回收，不能再領取餘量",
    },
    "time_budget.grant.plan_rejected": {
        "zh": "切分计划已被拒绝（{plan_code}），节点 {node} 不能领取余量",
        "en": "The slice plan was rejected ({plan_code}); node {node} cannot take a grant",
        "ja": "分割計画は拒否されました（{plan_code}）。ノード {node} は余りを受け取れません",
        "ko": "분할 계획이 거부되었습니다({plan_code}). 노드 {node}는 잔량을 받을 수 없습니다",
        "es": "El plan de reparto fue rechazado ({plan_code}); el nodo {node} no puede recibir una concesión",
        "fr": "Le plan de répartition a été rejeté ({plan_code}) ; le nœud {node} ne peut pas recevoir d’attribution",
        "de": "Der Aufteilungsplan wurde abgelehnt ({plan_code}); Knoten {node} kann keine Zuteilung erhalten",
        "ru": "План разбиения отклонён ({plan_code}); узел {node} не может получить надел",
        "pt": "O plano de divisão foi rejeitado ({plan_code}); o nó {node} não pode receber concessão",
        "zh-TW": "切分計畫已被拒絕（{plan_code}），節點 {node} 不能領取餘量",
    },
}


def message_key_for(operation: str, code: str) -> str:
    """操作 + 决策码 -> 稳定 i18n key（``time_budget.<op>.<code>``）。"""
    return "time_budget.%s.%s" % (operation, code)


def _current_lang() -> str:
    """当前界面语言；i18n 底座不可用或取值异常时回落到 ``zh``。"""
    try:
        from ..i18n import current as _current

        lang = _current()
    except Exception:  # noqa: BLE001  （取词失败不能阻断预算判定）
        return DEFAULT_LANG
    return lang if lang in SUPPORTED_LANGS else DEFAULT_LANG


def render_message(message_key: str, /, *, lang: Optional[str] = None,
                   **params: Any) -> str:
    """按 key 取词并格式化。

    第一个形参是**位置-only**（``/``）：调用方可以放心用 ``key=`` / ``code=``
    等关键字传格式化参数，不会撞上形参名（本项目已两次踩过
    ``TypeError: got multiple values for argument 'key'``）。
    key 不存在时返回 key 本身，缺语种时回落 ``zh``，格式化失败时返回原文。
    """
    texts = MESSAGE_TEXTS.get(message_key)
    if not texts:
        return message_key
    chosen = lang if lang in SUPPORTED_LANGS else _current_lang()
    text = texts.get(chosen) or texts.get(DEFAULT_LANG) or message_key
    if not params:
        return text
    try:
        return text.format(**params)
    except (KeyError, IndexError, ValueError):  # noqa: BLE001
        return text


def _fmt(value: Any) -> str:
    """数值的人类可读形式（只用于 i18n 参数，不承载结构化语义）。"""
    try:
        number = value if isinstance(value, Fraction) else Fraction(value)
    except (TypeError, ValueError):
        return str(value)
    if number.denominator == 1:
        return str(number.numerator)
    return ("%.3f" % float(number)).rstrip("0").rstrip(".")


def _to_float(value: Any) -> float:
    """Fraction / 数值 -> float（对外字段用，内部记账一律 Fraction）。"""
    if value is None:
        return 0.0
    if isinstance(value, Fraction):
        return float(value)
    return float(value)


def _frac_text(value: Fraction) -> str:
    """精确分数的可审计文本（``21/2`` 这种），供 ``to_dict`` 留痕。"""
    return "%d/%d" % (value.numerator, value.denominator)


class TimeBudgetConfigError(ValueError):
    """参数非法（负数/布尔/NaN/无穷/字符串/小数保底/重复 id），与业务结论无关。"""

    def __init__(self, field_name: str, value: Any, reason: str) -> None:
        self.field = str(field_name)
        self.value = value
        self.reason = str(reason)
        super().__init__("时间预算参数非法：%s=%r（%s）"
                         % (self.field, value, self.reason))

    def to_dict(self) -> Dict[str, Any]:
        """结构化错误（``repr`` 保证 JSON 可序列化，不猜原对象的类型）。"""
        return {"field": self.field, "value": repr(self.value),
                "reason": self.reason}


def _as_number(value: Any, field_name: str, *,
               integer: bool = False) -> Fraction:
    """数值归一：非负有限数 -> Fraction；布尔/字符串/NaN/无穷/负数 -> 配置错误。"""
    if isinstance(value, bool):
        raise TimeBudgetConfigError(field_name, value, "bool_not_number")
    if isinstance(value, Fraction):
        number = value
    elif isinstance(value, int):
        number = Fraction(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise TimeBudgetConfigError(field_name, value, "not_finite")
        number = Fraction(value)
    else:
        raise TimeBudgetConfigError(field_name, value, "not_number")
    if number < 0:
        raise TimeBudgetConfigError(field_name, value, "negative")
    if integer and number.denominator != 1:
        raise TimeBudgetConfigError(field_name, value, "not_integer")
    return number


def _as_total(value: Any) -> Fraction:
    return _as_number(value, "total_seconds")


def _as_seconds(value: Any) -> Fraction:
    return _as_number(value, "seconds")


def _as_weight(value: Any) -> Fraction:
    return _as_number(value, "weight")


def _as_floor(value: Any) -> int:
    return int(_as_number(value, "min_floor", integer=True))


def _as_node_id(value: Any, field_name: str = "node_id") -> str:
    """节点 id：``str`` / 整数，去首尾空白后必须非空。"""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise TimeBudgetConfigError(field_name, value, "not_node_id")
    text = str(value).strip()
    if not text:
        raise TimeBudgetConfigError(field_name, value, "empty_node_id")
    return text


def _lookup_key(value: Any) -> str:
    """查询用归一：不抛异常；认不出的一律当作未知节点（返回空串）。"""
    if isinstance(value, bool):
        return ""
    if isinstance(value, (str, int)):
        return str(value).strip()
    return ""


@dataclass(frozen=True)
class NodeSpec:
    """一个节点的切分参数：权重默认 1.0（即均分），最小保底默认 0 秒。"""

    node_id: str
    weight: Any = 1.0
    min_floor: Any = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "node_id", _as_node_id(self.node_id))
        object.__setattr__(self, "weight", _as_weight(self.weight))
        object.__setattr__(self, "min_floor", _as_floor(self.min_floor))


@dataclass(frozen=True)
class SlicePlan:
    """一次切分的完整结果；``ok=False`` 时 ``shares`` 为空、``reserve`` 为全额。

    ``shares`` 只装**计划内**节点：``share_of`` 返回 ``None`` 表示「未分配」
    （不在计划里），返回 ``0`` 才是「已分配为 0」——两者不可互相冒充。
    """

    ok: bool
    code: str
    total_exact: Fraction
    reserve_exact: Fraction
    shares: Mapping[str, int]
    required: Optional[int] = None
    available: Optional[Fraction] = None
    message_key: str = ""
    params: Mapping[str, Any] = field(default_factory=dict)

    @property
    def total(self) -> float:
        return float(self.total_exact)

    @property
    def reserve(self) -> float:
        return float(self.reserve_exact)

    @property
    def invariant_holds(self) -> bool:
        """``sum(shares) + reserve == total``（Fraction 精确比较）。"""
        return sum(self.shares.values(), 0) + self.reserve_exact == self.total_exact

    def share_of(self, node_id: Any) -> Optional[int]:
        """节点份额；``None`` = 未分配，``0`` = 已分配为 0。"""
        return self.shares.get(_lookup_key(node_id))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": bool(self.ok),
            "code": self.code,
            "total": self.total,
            "total_exact": _frac_text(self.total_exact),
            "reserve": self.reserve,
            "reserve_exact": _frac_text(self.reserve_exact),
            "shares": dict(self.shares),
            "required": self.required,
            "available": None if self.available is None else float(self.available),
            "message_key": self.message_key,
            "params": dict(self.params),
            "invariant_holds": self.invariant_holds,
        }


@dataclass(frozen=True)
class NodeState:
    """单个节点的状态快照（状态是显式字符串，不从数值反推）。"""

    node_id: str
    status: str
    share: Optional[int]
    remaining: float
    spent: float
    reclaimed: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "node_id": self.node_id,
            "status": self.status,
            "share": self.share,
            "remaining": self.remaining,
            "spent": self.spent,
            "reclaimed": self.reclaimed,
        }


@dataclass(frozen=True)
class SlicerDecision:
    """一次性操作的结论；``code`` 稳定，``message_key`` 供渲染层取词。"""

    ok: bool
    operation: str
    code: str
    node_id: str = ""
    consumed: float = 0.0
    remaining: float = 0.0
    overrun: float = 0.0
    reclaimed: float = 0.0
    granted: float = 0.0
    pool: float = 0.0
    status: str = STATE_UNALLOCATED
    message_key: str = ""
    params: Mapping[str, Any] = field(default_factory=dict)

    @property
    def message(self) -> str:
        """按当前语言渲染；词条缺失时回落 key 本身。"""
        if not self.message_key:
            return ""
        return render_message(self.message_key, **dict(self.params))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": bool(self.ok),
            "operation": self.operation,
            "code": self.code,
            "node_id": self.node_id,
            "consumed": self.consumed,
            "remaining": self.remaining,
            "overrun": self.overrun,
            "reclaimed": self.reclaimed,
            "granted": self.granted,
            "pool": self.pool,
            "status": self.status,
            "message_key": self.message_key,
            "params": dict(self.params),
        }


class _Account(object):
    """单节点记账：初始份额 + 追加额度 vs 剩余 / 已用。"""

    __slots__ = ("spec", "initial_share", "allocated", "remaining", "spent",
                 "reclaimed")

    def __init__(self, spec: NodeSpec, share: int) -> None:
        self.spec = spec
        self.initial_share = int(share)
        self.allocated = Fraction(share)
        self.remaining = Fraction(share)
        self.spent = Fraction(0)
        self.reclaimed = False


def _status(account: Optional[_Account]) -> str:
    """状态判定顺序：回收 > 份额为 0 > 耗尽 > 还有余额。"""
    if account is None:
        return STATE_UNALLOCATED
    if account.reclaimed:
        return STATE_RECLAIMED
    if account.allocated == 0:
        return STATE_ALLOCATED_ZERO
    if account.remaining == 0:
        return STATE_EXHAUSTED
    return STATE_ALLOCATED


def _normalize_specs(specs: Any) -> Tuple[NodeSpec, ...]:
    """规格归一：接受 ``NodeSpec`` 或裸字符串；重复 id 直接报错。"""
    if isinstance(specs, (str, bytes)):
        raise TimeBudgetConfigError("specs", specs, "not_a_sequence")
    try:
        items = list(specs)
    except TypeError:
        raise TimeBudgetConfigError("specs", specs, "not_iterable")
    out = []
    seen = set()
    for item in items:
        if isinstance(item, NodeSpec):
            spec = item
        elif isinstance(item, str):
            spec = NodeSpec(item)
        else:
            raise TimeBudgetConfigError("specs", item, "unsupported_item")
        if spec.node_id in seen:
            raise TimeBudgetConfigError("node_id", spec.node_id, "duplicate")
        seen.add(spec.node_id)
        out.append(spec)
    return tuple(out)


def _build_plan(total: Fraction, specs: Tuple[NodeSpec, ...]) -> SlicePlan:
    """保底先兑现，剩余额度按权重做最大余数分配；小数尾巴进 reserve。"""
    floors = [spec.min_floor for spec in specs]
    required = sum(floors)
    if required > total:
        params = {"required": _fmt(required), "available": _fmt(total)}
        return SlicePlan(
            ok=False, code=CODE_FLOOR_EXCEEDS, total_exact=total,
            reserve_exact=total, shares=MappingProxyType({}),
            required=required, available=total,
            message_key=message_key_for("plan", CODE_FLOOR_EXCEEDS),
            params=MappingProxyType(params))
    if not specs:
        params = {"nodes": "0", "total": _fmt(total), "reserve": _fmt(total)}
        return SlicePlan(
            ok=True, code=CODE_OK, total_exact=total, reserve_exact=total,
            shares=MappingProxyType({}),
            message_key=message_key_for("plan", CODE_OK),
            params=MappingProxyType(params))
    whole = int(total)
    fractional = total - whole
    pool_units = whole - required
    weight_sum = sum((spec.weight for spec in specs), Fraction(0))
    ideals = [Fraction(pool_units) * spec.weight / weight_sum for spec in specs]
    bases = [int(ideal) for ideal in ideals]
    units = pool_units - sum(bases)
    order = sorted(range(len(specs)),
                   key=lambda i: (-(ideals[i] - bases[i]), i))
    shares = {specs[i].node_id: floors[i] + bases[i]
              for i in range(len(specs))}
    give = min(units, len(specs))
    for position in range(give):
        shares[specs[order[position]].node_id] += 1
    reserve = fractional + (units - give)
    params = {"nodes": str(len(specs)), "total": _fmt(total),
              "reserve": _fmt(reserve)}
    return SlicePlan(
        ok=True, code=CODE_OK, total_exact=total, reserve_exact=reserve,
        shares=MappingProxyType(shares), required=required, available=total,
        message_key=message_key_for("plan", CODE_OK),
        params=MappingProxyType(params))


class TimeBudgetSlicer(object):
    """总时间预算的切分与运行期记账（单线程使用，不做加锁）。"""

    def __init__(self, total_seconds: Any, specs: Any) -> None:
        self._total = _as_total(total_seconds)
        self._specs = _normalize_specs(specs)
        if self._specs:
            weight_sum = sum((spec.weight for spec in self._specs), Fraction(0))
            if weight_sum <= 0:
                raise TimeBudgetConfigError("weight", 0, "all_zero_weights")
        self._plan = _build_plan(self._total, self._specs)
        self._accounts: Dict[str, _Account] = {}
        self._pool = Fraction(0)
        if self._plan.ok:
            self._pool = self._plan.reserve_exact
            for spec in self._specs:
                self._accounts[spec.node_id] = _Account(
                    spec, self._plan.shares[spec.node_id])

    # ── 只读视图 ────────────────────────────────────────────────
    @property
    def plan(self) -> SlicePlan:
        return self._plan

    @property
    def total_seconds(self) -> float:
        return float(self._total)

    @property
    def reserve_seconds(self) -> float:
        return self._plan.reserve

    @property
    def pool_seconds(self) -> float:
        return float(self._pool)

    def node_state(self, node_id: Any) -> NodeState:
        """单节点状态；未知节点返回 ``unallocated`` + ``share=None``。"""
        key = _lookup_key(node_id)
        account = self._accounts.get(key)
        if account is None:
            return NodeState(node_id=key, status=STATE_UNALLOCATED, share=None,
                             remaining=0.0, spent=0.0, reclaimed=False)
        return NodeState(
            node_id=key, status=_status(account),
            share=account.initial_share,
            remaining=float(account.remaining),
            spent=float(account.spent),
            reclaimed=bool(account.reclaimed))

    def snapshot(self) -> Dict[str, Any]:
        """整体快照；``accounts_balanced`` 是记账恒等式的布尔读数。"""
        remaining = sum((a.remaining for a in self._accounts.values()),
                        Fraction(0))
        spent = sum((a.spent for a in self._accounts.values()), Fraction(0))
        balanced: Optional[bool] = None
        if self._plan.ok:
            balanced = (self._pool + remaining + spent) == self._total
        return {
            "planned": bool(self._plan.ok),
            "plan_code": self._plan.code,
            "total": float(self._total),
            "reserve": self._plan.reserve,
            "pool": float(self._pool),
            "remaining_total": float(remaining),
            "spent_total": float(spent),
            "accounts_balanced": balanced,
            "nodes": [self.node_state(node_id).to_dict()
                      for node_id in self._accounts],
        }

    # ── 运行期操作 ──────────────────────────────────────────────
    def consume(self, node_id: Any, seconds: Any) -> SlicerDecision:
        """消耗时间；超出份额返回 ``overrun``，余额夹到 0，绝不为负。"""
        amount = _as_seconds(seconds)
        key = _lookup_key(node_id)
        if not self._plan.ok:
            return self._plan_rejected("consume", key)
        account = self._accounts.get(key)
        if account is None:
            return self._decision(
                "consume", False, CODE_NODE_UNALLOCATED, key,
                params={"node": key})
        if account.reclaimed:
            return self._decision(
                "consume", False, CODE_NODE_RECLAIMED, key,
                params={"node": key})
        remaining = account.remaining
        if amount > remaining:
            overrun = amount - remaining
            account.spent += remaining
            account.remaining = Fraction(0)
            return self._decision(
                "consume", False, CODE_OVERRUN, key,
                consumed=remaining, overrun=overrun, remaining=Fraction(0),
                params={"node": key, "requested": _fmt(amount),
                        "consumed": _fmt(remaining),
                        "overrun": _fmt(overrun)})
        account.spent += amount
        account.remaining = remaining - amount
        return self._decision(
            "consume", True, CODE_OK, key,
            consumed=amount, remaining=account.remaining,
            params={"node": key, "consumed": _fmt(amount),
                    "remaining": _fmt(account.remaining)})

    def reclaim(self, node_id: Any, unused_seconds: Any) -> SlicerDecision:
        """把某节点未用完的时间还给池子；同一节点只允许回收一次。

        声明量必须等于账面余额（不一致返回 ``reclaim_mismatch``），
        否则池子里会凭空多出或少掉时间。
        """
        amount = _as_seconds(unused_seconds)
        key = _lookup_key(node_id)
        if not self._plan.ok:
            return self._plan_rejected("reclaim", key)
        account = self._accounts.get(key)
        if account is None:
            return self._decision(
                "reclaim", False, CODE_NODE_UNALLOCATED, key,
                params={"node": key})
        if account.reclaimed:
            return self._decision(
                "reclaim", False, CODE_ALREADY_RECLAIMED, key,
                params={"node": key})
        if amount != account.remaining:
            return self._decision(
                "reclaim", False, CODE_RECLAIM_MISMATCH, key,
                remaining=account.remaining,
                params={"node": key, "declared": _fmt(amount),
                        "expected": _fmt(account.remaining)})
        account.reclaimed = True
        account.remaining = Fraction(0)
        self._pool += amount
        return self._decision(
            "reclaim", True, CODE_OK, key,
            reclaimed=amount, pool=self._pool,
            params={"node": key, "reclaimed": _fmt(amount),
                    "pool": _fmt(self._pool)})

    def grant(self, node_id: Any, seconds: Any) -> SlicerDecision:
        """把池子里的余量拨给后续节点；池子不够返回 ``pool_insufficient``。"""
        amount = _as_seconds(seconds)
        key = _lookup_key(node_id)
        if not self._plan.ok:
            return self._plan_rejected("grant", key)
        account = self._accounts.get(key)
        if account is None:
            return self._decision(
                "grant", False, CODE_NODE_UNALLOCATED, key,
                params={"node": key})
        if account.reclaimed:
            return self._decision(
                "grant", False, CODE_NODE_RECLAIMED, key,
                params={"node": key})
        if amount > self._pool:
            return self._decision(
                "grant", False, CODE_POOL_INSUFFICIENT, key,
                remaining=account.remaining, pool=self._pool,
                params={"node": key, "requested": _fmt(amount),
                        "available": _fmt(self._pool)})
        self._pool -= amount
        account.allocated += amount
        account.remaining += amount
        return self._decision(
            "grant", True, CODE_OK, key,
            granted=amount, remaining=account.remaining, pool=self._pool,
            params={"node": key, "granted": _fmt(amount),
                    "remaining": _fmt(account.remaining),
                    "pool": _fmt(self._pool)})

    # ── 内部 ────────────────────────────────────────────────────
    def _plan_rejected(self, operation: str, node_id: str) -> SlicerDecision:
        params = {"node": node_id, "plan_code": self._plan.code}
        return self._decision(operation, False, CODE_PLAN_REJECTED, node_id,
                              params=params)

    def _decision(self, operation: str, ok: bool, code: str, node_id: str, *,
                  consumed: Any = 0, remaining: Any = 0, overrun: Any = 0,
                  reclaimed: Any = 0, granted: Any = 0, pool: Any = 0,
                  params: Optional[Mapping[str, Any]] = None) -> SlicerDecision:
        """统一构造决策：数值转 float、状态现算、文本只给 key。"""
        account = self._accounts.get(node_id)
        return SlicerDecision(
            ok=bool(ok), operation=operation, code=code, node_id=node_id,
            consumed=_to_float(consumed), remaining=_to_float(remaining),
            overrun=_to_float(overrun), reclaimed=_to_float(reclaimed),
            granted=_to_float(granted), pool=_to_float(pool),
            status=_status(account),
            message_key=message_key_for(operation, code),
            params=MappingProxyType(dict(params or {})))
