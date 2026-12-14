# -*- coding: utf-8 -*-
"""跨设备待办队列：手机丢一件事进来，云服务器排队，回宿舍的笔记本接着做。

定位
----
纯标准库、单文件、四端可跑的**库层**。它不建连、不探测设备、不执行任务：
「哪台设备来领」由调用方带 ``owner`` 走进来，「租约何时到期」也由调用方以
整数毫秒时间传入（``now_ms`` / ``ttl_ms``）。因此 Windows / Linux / macOS /
Termux 共用同一份代码，模块内**不 import time**，也没有任何
``os.name`` / ``sys.platform`` 分支。

四态 + 租约
-----------
``QUEUED``（排队）→ ``RUNNING``（被某台设备领走）→ ``DONE`` / ``FAILED``。
租约 :class:`Lease` 只带两样东西：``owner``（设备 id）与 ``expires_at_ms``
（= 领走时的 ``now_ms`` + 调用方给的 ``ttl_ms``）。认领走
:meth:`TaskQueue.claim_next`（按优先级与 ``seq`` 取队首）或
:meth:`TaskQueue.lease`（指定条目），两条路径落同一种租约。

超时不许静默丢弃
----------------
:meth:`TaskQueue.expire_leases` 把「已到期的 RUNNING」逐条转成两种**显式**
结论之一，并全部写进 :class:`ExpireReport`：

* ``requeued``：还可重试，回到 ``QUEUED``，``lease_expiries`` 加一；
* ``abandoned``：本次过期后的租约过期次数已超过 ``max_lease_expiries``，
  进 ``FAILED`` 且 ``reason=attempts_exhausted``（后者是任务书钉死的协议
  值，保留原文，避免上层按值分支失效）。

两者的区别**不是**「还剩多少时间」：同一次扫描里两条租约可以拥有完全相同的
``expires_at_ms`` 与剩余时长，结论仍可不同——分岔只看 ``lease_expiries`` 是否
越过 ``max_lease_expiries``。这一点有独立断言，防止后来者把判定改成按时间猜。

命名口径（刻意不叫 ``attempts``）
--------------------------------
``lease_expiries`` = **该条目租约已过期的次数**；认领本身不增加，只有
:meth:`TaskQueue.expire_leases` 判定过期时才 +1。本项目另一条线的
``attempts`` 是「认领即计一次的累计尝试次数」，同一个词两个语义，收口时必然
串错。字段名是最强的那层文档，因此这里直接改名，而不是只写 docstring：读代码
的人不会去翻注释。``FAILED`` 时的 ``reason`` 仍叫 ``attempts_exhausted``，
那是任务书要求的稳定协议值，与本地字段名无关。

同优先级稳定序
--------------
条目 ``seq`` 从 :data:`FIRST_SEQ`（= 1）起单调递增，每次入队 +1。出队排序键
是 ``(-priority, seq)``：优先级数值越大越先出，同级严格按 ``seq`` 升序。
排序显式写在 :meth:`TaskQueue._order` 里，不依赖 ``dict`` / ``set`` 的迭代
顺序，因此同优先级 20 条乱序入队后，出队顺序必然等于入队顺序。

入队幂等
--------
``dedupe_key=None`` 表示**不参与去重**（每次都新增）；非空字符串按键去重，
重复入队返回既有条目且不新增、不改变 ``lease_expiries``。``dedupe_key=""`` 是
显式空串，一律报 :class:`InvalidDedupeKey`（``code=invalid_dedupe_key``）：
空串键会把所有「没命名」的任务并成一条，是最危险的静默合并；想表达
「不去重」请传 ``None``，不要传空串。

容量上限与长跑出路
------------------
``capacity`` 为 ``None`` 表示不限；非负整数表示硬上限，按**当前保留的全部
条目**计（含 ``DONE`` / ``FAILED``）。满了抛 :class:`QueueFull`（带
``current`` / ``capacity``），**绝不淘汰最旧条目**。``capacity=0`` 与
``capacity=None`` 是两件事：前者明确「一条也不许入」，首次入队即满；后者
一条也不限。

长跑必然撞满，本模块选择的出路是**显式清理**：
:meth:`TaskQueue.purge_finished` 删除终态条目并返回 ``removed_ids`` /
``removed_count`` / ``kept_finished``，绝不静默；``keep_last`` 可保留最近 N 条
终态供审计。清理会释放对应的 ``dedupe_key``（之后同 key 入队视为新任务）。
另提供 :attr:`TaskQueue.active_count` 与 :attr:`TaskQueue.finished_count`，
把「活跃压力」与「历史压力」分开可见。

没有采用「历史保留上限」硬上限：历史满时 :meth:`TaskQueue.complete` /
:meth:`TaskQueue.fail` 只能二选一——抛错（任务无法收尾）或静默淘汰（禁止），
两者都比显式清理差。

并发安全（明确表态）
--------------------
**非线程安全、非协程安全。** :meth:`TaskQueue.claim_next` 是「扫描 + 改状态」
两步，两个线程/协程同时调用可能领走同一条任务。本模块**刻意不加锁**（不 import
``threading`` / ``asyncio``，不创建 ``Lock`` / ``RLock``），调用方必须串行化：
单线程事件循环、单协程，或由调用方自己的锁保护。跨设备场景还需要一个仲裁者
（例如云服务器串行处理），本模块不提供分布式锁。留白会让人误以为它能并发，
所以这里写死，并有一条源码级断言守着。

不可变快照与只追加事件
----------------------
:meth:`TaskQueue.snapshot` 返回冻结的 :class:`TaskEntry`；条目上的 ``events``
是**只追加**的事件元组，每次状态转移落一条 :class:`TaskEvent`。入队本身不是
状态变更，不落事件，因此「状态变更 N 次后 ``len(events) == N``」逐字成立。
事件对象是冻结的，后续转移不会改写旧事件的任何字段。

多语言
------
用户可见文本只存在于 :data:`MESSAGE_TEXTS`（10 个预设语种，占位符跨语种
一致），取词走 :func:`render_message`。按本任务「只新建两个文件、不改既有
文件」的硬约束，词条块暂存在本模块内，集成方整块搬进
``xlly_harness/i18n.py`` 与 ``i18n_data/*.py`` 即可，调用点无需改动。
取词函数的第一个形参是**位置-only**的 ``message_key``，调用方可以放心用
``key=`` / ``code=`` 这类关键字传格式化参数。

预算
----
受 ``tests/code_budget_test.py`` 的「单文件 ≤1200 行、单函数 ≤120 行」约束；
新增逻辑请另起函数，不要靠删注释或压空行腾额度。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "SCHEMA",
    "STATE_QUEUED",
    "STATE_RUNNING",
    "STATE_DONE",
    "STATE_FAILED",
    "STATES",
    "FIRST_SEQ",
    "REASON_ATTEMPTS_EXHAUSTED",
    "REASON_FAILED",
    "DECISION_REQUEUED",
    "DECISION_ABANDONED",
    "SUPPORTED_LANGS",
    "DEFAULT_LANG",
    "MESSAGE_TEXTS",
    "TaskQueueError",
    "TaskQueueConfigError",
    "QueueFull",
    "InvalidDedupeKey",
    "LeaseConflict",
    "Lease",
    "TaskEvent",
    "TaskEntry",
    "EnqueueOutcome",
    "ExpireOutcome",
    "ExpireReport",
    "PurgeReport",
    "TaskQueue",
    "render_message",
    "status_text",
]

#: 队列口径标识（进快照自证，不影响排序与状态机）。
SCHEMA = "xlly.task_queue/1"

#: 四态；字符串是稳定协议值，不随界面文案改动。
STATE_QUEUED = "queued"
STATE_RUNNING = "running"
STATE_DONE = "done"
STATE_FAILED = "failed"
STATES = (STATE_QUEUED, STATE_RUNNING, STATE_DONE, STATE_FAILED)

#: 入队序号起点；显式声明，测试据此断言「从 1 起、每次 +1」。
FIRST_SEQ = 1

#: 失败原因（稳定值，上层按值分支，不解析文案）。
REASON_ATTEMPTS_EXHAUSTED = "attempts_exhausted"
REASON_FAILED = "failed"

#: 租约过期的两种显式结论。
DECISION_REQUEUED = "requeued"
DECISION_ABANDONED = "abandoned"

#: 预设语种；与 ``xlly_harness.i18n.LANGS`` 保持一致。
SUPPORTED_LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")
DEFAULT_LANG = "zh"

#: 词条块：key -> {语种: 文案}。占位符跨语种必须完全一致（测试逐 key 校验）。
MESSAGE_TEXTS: Dict[str, Dict[str, str]] = {
    "task_queue.err.config": {
        "zh": "任务队列参数非法：{field}={value}（期望 {expectation}）",
        "en": "invalid task queue option: {field}={value} (expected {expectation})",
        "ja": "タスクキューのパラメータが不正です：{field}={value}（期待値 {expectation}）",
        "ko": "작업 큐 매개변수가 잘못되었습니다: {field}={value} (기대값 {expectation})",
        "es": "opción no válida de la cola de tareas: {field}={value} (se esperaba {expectation})",
        "fr": "option invalide de la file de tâches : {field}={value} (attendu : {expectation})",
        "de": "ungültige Option der Aufgabenwarteschlange: {field}={value} (erwartet: {expectation})",
        "ru": "недопустимый параметр очереди задач: {field}={value} (ожидалось {expectation})",
        "pt": "opção inválida da fila de tarefas: {field}={value} (esperado {expectation})",
        "zh-TW": "任務佇列參數非法：{field}={value}（期望 {expectation}）",
    },
    "task_queue.err.queue_full": {
        "zh": "队列已满：当前 {current} 条、上限 {capacity} 条，拒绝入队（不会静默丢弃最旧条目）",
        "en": "queue is full: {current} of {capacity}; enqueue rejected (the oldest entry is never silently dropped)",
        "ja": "キューが満杯です：現在 {current}/{capacity} 件。入隊を拒否しました（最古の項目を黙って捨てることはありません）",
        "ko": "큐가 가득 찼습니다: 현재 {current}/{capacity}개. 입장을 거부했습니다(가장 오래된 항목을 조용히 버리지 않습니다)",
        "es": "la cola está llena: {current} de {capacity}; se rechazó el encolado (nunca se descarta en silencio el más antiguo)",
        "fr": "la file est pleine : {current}/{capacity} ; mise en file refusée (l’élément le plus ancien n’est jamais supprimé en silence)",
        "de": "Warteschlange voll: {current} von {capacity}; Aufnahme abgelehnt (der älteste Eintrag wird nie stillschweigend verworfen)",
        "ru": "очередь заполнена: {current} из {capacity}; постановка отклонена (самая старая запись никогда не удаляется молча)",
        "pt": "a fila está cheia: {current} de {capacity}; entrada recusada (o item mais antigo nunca é descartado em silêncio)",
        "zh-TW": "佇列已滿：目前 {current} 筆、上限 {capacity} 筆，拒絕入隊（不會靜默丟棄最舊條目）",
    },
    "task_queue.err.invalid_dedupe_key": {
        "zh": "去重键不能是空串（{dedupe_key}）：显式空串会把所有未命名任务并成一条，是最危险的静默合并；不去重请传 None，不要传空串",
        "en": "dedupe_key must not be an empty string ({dedupe_key}): an explicit empty string would merge every unnamed task into one, the most dangerous silent merge; pass None to disable dedupe, not an empty string",
        "ja": "重複排除キーに空文字列は使えません（{dedupe_key}）：明示的な空文字列は名前のないタスクをすべて 1 件に統合してしまい、最も危険な暗黙の統合になります。重複排除しない場合は None を渡してください",
        "ko": "중복 제거 키는 빈 문자열일 수 없습니다({dedupe_key}). 명시적 빈 문자열은 이름 없는 모든 작업을 하나로 합치는 가장 위험한 암묵적 병합입니다. 중복 제거를 끄려면 None을 전달하세요",
        "es": "dedupe_key no puede ser una cadena vacía ({dedupe_key}): una cadena vacía explícita fusionaría todas las tareas sin nombre en una sola, la fusión silenciosa más peligrosa; pase None para desactivar la deduplicación",
        "fr": "dedupe_key ne peut pas être une chaîne vide ({dedupe_key}) : une chaîne vide explicite fusionnerait toutes les tâches non nommées en une seule, la fusion silencieuse la plus dangereuse ; passez None pour désactiver la déduplication",
        "de": "dedupe_key darf keine leere Zeichenkette sein ({dedupe_key}): Eine explizite leere Zeichenkette würde alle unbenannten Aufgaben zu einer einzigen zusammenführen – die gefährlichste stille Zusammenführung; übergeben Sie None, um die Deduplizierung zu deaktivieren",
        "ru": "dedupe_key не может быть пустой строкой ({dedupe_key}): явная пустая строка объединит все безымянные задачи в одну — самое опасное молчаливое слияние; передайте None, чтобы отключить дедупликацию",
        "pt": "dedupe_key não pode ser uma string vazia ({dedupe_key}): uma string vazia explícita fundiria todas as tarefas sem nome em uma só, a fusão silenciosa mais perigosa; passe None para desativar a deduplicação",
        "zh-TW": "去重鍵不能是空字串（{dedupe_key}）：顯式空字串會把所有未命名任務併成一條，是最危險的靜默合併；不去重請傳 None，不要傳空字串",
    },
    "task_queue.err.conflict": {
        "zh": "任务 {entry_id} 当前状态是 {state}，不能执行 {op}",
        "en": "task {entry_id} is in state {state} and cannot perform {op}",
        "ja": "タスク {entry_id} は現在 {state} のため、{op} を実行できません",
        "ko": "작업 {entry_id}의 현재 상태는 {state}이므로 {op}을(를) 수행할 수 없습니다",
        "es": "la tarea {entry_id} está en estado {state} y no puede ejecutar {op}",
        "fr": "la tâche {entry_id} est à l’état {state} et ne peut pas exécuter {op}",
        "de": "Aufgabe {entry_id} ist im Zustand {state} und kann {op} nicht ausführen",
        "ru": "задача {entry_id} находится в состоянии {state} и не может выполнить {op}",
        "pt": "a tarefa {entry_id} está no estado {state} e não pode executar {op}",
        "zh-TW": "任務 {entry_id} 目前狀態是 {state}，不能執行 {op}",
    },
    "task_queue.status.queued": {
        "zh": "排队中",
        "en": "queued",
        "ja": "待機中",
        "ko": "대기 중",
        "es": "en cola",
        "fr": "en file",
        "de": "in Warteschlange",
        "ru": "в очереди",
        "pt": "na fila",
        "zh-TW": "排隊中",
    },
    "task_queue.status.running": {
        "zh": "执行中",
        "en": "running",
        "ja": "実行中",
        "ko": "실행 중",
        "es": "en ejecución",
        "fr": "en cours",
        "de": "läuft",
        "ru": "выполняется",
        "pt": "em execução",
        "zh-TW": "執行中",
    },
    "task_queue.status.done": {
        "zh": "已完成",
        "en": "done",
        "ja": "完了",
        "ko": "완료",
        "es": "hecho",
        "fr": "terminé",
        "de": "erledigt",
        "ru": "готово",
        "pt": "concluído",
        "zh-TW": "已完成",
    },
    "task_queue.status.failed": {
        "zh": "已失败",
        "en": "failed",
        "ja": "失敗",
        "ko": "실패",
        "es": "fallido",
        "fr": "échoué",
        "de": "fehlgeschlagen",
        "ru": "ошибка",
        "pt": "falhou",
        "zh-TW": "已失敗",
    },
    "task_queue.lease.granted": {
        "zh": "任务 {entry_id} 已由设备 {owner} 领取，租约到期 {expires_at_ms}（毫秒）",
        "en": "task {entry_id} leased by device {owner}; the lease expires at {expires_at_ms} (ms)",
        "ja": "タスク {entry_id} はデバイス {owner} が取得しました。リースの期限は {expires_at_ms}（ミリ秒）です",
        "ko": "작업 {entry_id}을(를) 장치 {owner}가 가져갔습니다. 임대 만료 시각은 {expires_at_ms}(밀리초)입니다",
        "es": "la tarea {entry_id} fue arrendada por el dispositivo {owner}; el arriendo vence en {expires_at_ms} (ms)",
        "fr": "la tâche {entry_id} a été prise par l’appareil {owner} ; le bail expire à {expires_at_ms} (ms)",
        "de": "Aufgabe {entry_id} wurde von Gerät {owner} übernommen; die Lease läuft ab bei {expires_at_ms} (ms)",
        "ru": "задача {entry_id} взята устройством {owner}; срок аренды истекает в {expires_at_ms} (мс)",
        "pt": "a tarefa {entry_id} foi reservada pelo dispositivo {owner}; o lease expira em {expires_at_ms} (ms)",
        "zh-TW": "任務 {entry_id} 已由裝置 {owner} 領取，租約到期 {expires_at_ms}（毫秒）",
    },
    "task_queue.expire.requeued": {
        "zh": "任务 {entry_id} 的租约已在 {expires_at_ms} 到期（当前 {now_ms}），已重新排队；该条目租约累计过期 {lease_expiries} 次",
        "en": "the lease of task {entry_id} expired at {expires_at_ms} (now {now_ms}); requeued; this entry has had {lease_expiries} lease expiries",
        "ja": "タスク {entry_id} のリースは {expires_at_ms} に期限切れ（現在 {now_ms}）。再待機に入れました。この項目のリース期限切れは通算 {lease_expiries} 回です",
        "ko": "작업 {entry_id}의 임대가 {expires_at_ms}에 만료되었습니다(현재 {now_ms}). 다시 대기열에 넣었습니다. 이 항목의 임대 만료는 총 {lease_expiries}회입니다",
        "es": "el arriendo de la tarea {entry_id} venció en {expires_at_ms} (ahora {now_ms}); se reencoló; esta entrada acumula {lease_expiries} vencimientos de arriendo",
        "fr": "le bail de la tâche {entry_id} a expiré à {expires_at_ms} (maintenant {now_ms}) ; remis en file ; cette entrée cumule {lease_expiries} expirations de bail",
        "de": "Die Lease der Aufgabe {entry_id} ist bei {expires_at_ms} abgelaufen (jetzt {now_ms}); erneut eingereiht; dieser Eintrag hat {lease_expiries} Lease-Abläufe",
        "ru": "аренда задачи {entry_id} истекла в {expires_at_ms} (сейчас {now_ms}); задача возвращена в очередь; всего истечений аренды: {lease_expiries}",
        "pt": "o lease da tarefa {entry_id} expirou em {expires_at_ms} (agora {now_ms}); reenfileirada; esta entrada acumula {lease_expiries} expirações de lease",
        "zh-TW": "任務 {entry_id} 的租約已在 {expires_at_ms} 到期（目前 {now_ms}），已重新排隊；該條目租約累計過期 {lease_expiries} 次",
    },
    "task_queue.expire.abandoned": {
        "zh": "任务 {entry_id} 的租约已在 {expires_at_ms} 到期（当前 {now_ms}）；租约累计过期 {lease_expiries} 次、超过上限 {max_lease_expiries}，转入失败：{reason}",
        "en": "the lease of task {entry_id} expired at {expires_at_ms} (now {now_ms}); {lease_expiries} lease expiries exceed the limit {max_lease_expiries}, marked failed: {reason}",
        "ja": "タスク {entry_id} のリースは {expires_at_ms} に期限切れ（現在 {now_ms}）。リース期限切れ {lease_expiries} 回が上限 {max_lease_expiries} を超えたため失敗にしました：{reason}",
        "ko": "작업 {entry_id}의 임대가 {expires_at_ms}에 만료되었습니다(현재 {now_ms}). 임대 만료 {lease_expiries}회가 상한 {max_lease_expiries}를 초과하여 실패로 전환했습니다: {reason}",
        "es": "el arriendo de la tarea {entry_id} venció en {expires_at_ms} (ahora {now_ms}); los {lease_expiries} vencimientos de arriendo superan el límite {max_lease_expiries}, marcada como fallida: {reason}",
        "fr": "le bail de la tâche {entry_id} a expiré à {expires_at_ms} (maintenant {now_ms}) ; {lease_expiries} expirations de bail dépassent la limite {max_lease_expiries}, marquée en échec : {reason}",
        "de": "Die Lease der Aufgabe {entry_id} ist bei {expires_at_ms} abgelaufen (jetzt {now_ms}); {lease_expiries} Lease-Abläufe überschreiten das Limit {max_lease_expiries}, als fehlgeschlagen markiert: {reason}",
        "ru": "аренда задачи {entry_id} истекла в {expires_at_ms} (сейчас {now_ms}); истечений аренды {lease_expiries} больше предела {max_lease_expiries}, задача переведена в ошибку: {reason}",
        "pt": "o lease da tarefa {entry_id} expirou em {expires_at_ms} (agora {now_ms}); {lease_expiries} expirações de lease excedem o limite {max_lease_expiries}, marcada como falha: {reason}",
        "zh-TW": "任務 {entry_id} 的租約已在 {expires_at_ms} 到期（目前 {now_ms}）；租約累計過期 {lease_expiries} 次、超過上限 {max_lease_expiries}，轉入失敗：{reason}",
    },
}


def _current_lang() -> str:
    """当前界面语言；i18n 底座不可用或取值异常时回落到 ``zh``。"""
    try:
        from ..i18n import current as _current

        lang = _current()
    except Exception:  # noqa: BLE001  （取词失败不能阻断队列状态机）
        return DEFAULT_LANG
    return lang if lang in SUPPORTED_LANGS else DEFAULT_LANG


def render_message(message_key: str, /, *, lang: Optional[str] = None,
                   **params: Any) -> str:
    """按 key 取词并格式化。

    第一个形参是**位置-only**（``/``）且不叫 ``key``：调用方可以放心用
    ``key=`` / ``code=`` 等关键字传格式化参数，不会撞上形参名（本项目已两次
    踩过 ``TypeError: got multiple values for argument 'key'``）。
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
    except (KeyError, IndexError, ValueError):
        return text


#: 四态 -> 状态文案 key；未知状态原样返回，不臆造翻译。
_STATUS_KEYS = {
    STATE_QUEUED: "task_queue.status.queued",
    STATE_RUNNING: "task_queue.status.running",
    STATE_DONE: "task_queue.status.done",
    STATE_FAILED: "task_queue.status.failed",
}


def status_text(state: str, /, *, lang: Optional[str] = None) -> str:
    """状态 -> 当前界面语言文案；未知状态原样返回（不吞信息）。"""
    text = str(state or "")
    message_key = _STATUS_KEYS.get(text)
    if message_key is None:
        return text
    return render_message(message_key, lang=lang)


# ── 异常：参数错误与容量拒绝都是显式失败，不静默 ──────────────

class TaskQueueError(ValueError):
    """任务队列的所有显式失败基类。"""


class TaskQueueConfigError(TaskQueueError):
    """参数非法（容量、时间、优先级、owner、尝试次数）。"""

    def __init__(self, field_name: str, value: Any, expectation: str) -> None:
        self.field = field_name
        self.value = value
        self.expectation = expectation
        self.code = "config"
        super().__init__(render_message(
            "task_queue.err.config", field=field_name, value=value,
            expectation=expectation))


class QueueFull(TaskQueueError):
    """容量已满；带当前长度与上限，明确拒绝入队（不淘汰最旧条目）。"""

    def __init__(self, current: int, capacity: int) -> None:
        self.current = int(current)
        self.capacity = int(capacity)
        self.code = "queue_full"
        super().__init__(render_message(
            "task_queue.err.queue_full", current=self.current,
            capacity=self.capacity))


class InvalidDedupeKey(TaskQueueError):
    """显式空串（或非字符串）去重键；空串会静默合并所有未命名任务。"""

    def __init__(self, raw: Any) -> None:
        self.dedupe_key = raw
        self.code = "invalid_dedupe_key"
        super().__init__(render_message(
            "task_queue.err.invalid_dedupe_key", dedupe_key=repr(raw)))


class LeaseConflict(TaskQueueError):
    """租约/完成/失败操作与条目当前状态不匹配。"""

    def __init__(self, entry_id: str, state: str, operation: str) -> None:
        self.entry_id = entry_id
        self.state = state
        self.op = operation
        self.code = "conflict"
        super().__init__(render_message(
            "task_queue.err.conflict", entry_id=entry_id, state=state,
            op=operation))


# ── 数据模型（对外一律冻结） ─────────────────────────────────

@dataclass(frozen=True)
class Lease:
    """一次认领的租约：谁领的、何时到期（毫秒时间戳，调用方给的时钟）。"""

    owner: str
    expires_at_ms: int
    granted_at_ms: int

    def is_expired(self, now_ms: int) -> bool:
        """到点即过期（``now_ms >= expires_at_ms``），与扫描口径一致。"""
        return int(now_ms) >= int(self.expires_at_ms)


@dataclass(frozen=True)
class TaskEvent:
    """一次状态转移的只追加事件；冻结，后续转移不会改写旧事件字段。"""

    index: int
    op: str
    state: str
    ts_ms: int
    lease_expiries: int = 0
    owner: str = ""
    expires_at_ms: int = 0
    reason: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "index": int(self.index),
            "op": self.op,
            "state": self.state,
            "ts_ms": int(self.ts_ms),
            "lease_expiries": int(self.lease_expiries),
            "owner": self.owner,
            "expires_at_ms": int(self.expires_at_ms),
            "reason": self.reason,
        }


@dataclass(frozen=True)
class TaskEntry:
    """条目快照（不可变）；``events`` 为只追加事件元组。"""

    entry_id: str
    seq: int
    priority: int
    task: str
    dedupe_key: Optional[str]
    state: str
    lease_expiries: int
    owner: str
    lease_expires_at_ms: int
    reason: str
    created_ms: int
    updated_ms: int
    events: Tuple[TaskEvent, ...] = ()

    @property
    def lease(self) -> Optional[Lease]:
        """RUNNING 且租约字段完整时返回租约，否则 ``None``。"""
        if self.state != STATE_RUNNING:
            return None
        return Lease(owner=self.owner, expires_at_ms=self.lease_expires_at_ms,
                     granted_at_ms=self.updated_ms)


@dataclass(frozen=True)
class EnqueueOutcome:
    """一次入队的结果：``created=False`` 表示命中去重、返回既有条目。"""

    entry: TaskEntry
    created: bool
    merged: bool

    @property
    def entry_id(self) -> str:
        return self.entry.entry_id


@dataclass(frozen=True)
class ExpireOutcome:
    """一条过期租约的结论；``decision`` 只有 requeued / abandoned 两种。"""

    entry_id: str
    decision: str
    owner: str
    expires_at_ms: int
    checked_at_ms: int
    lease_expiries: int
    state: str
    reason: str = ""

    @property
    def remaining_ms(self) -> int:
        """剩余租约时长；到点扫描时恒为 0，只作对照读数，不参与判定。"""
        return int(self.expires_at_ms) - int(self.checked_at_ms)


@dataclass(frozen=True)
class ExpireReport:
    """一次 ``expire_leases`` 的全账：每条过期租约都在 ``outcomes`` 里。"""

    outcomes: Tuple[ExpireOutcome, ...] = ()
    checked_at_ms: int = 0

    @property
    def requeued(self) -> Tuple[str, ...]:
        return tuple(o.entry_id for o in self.outcomes
                     if o.decision == DECISION_REQUEUED)

    @property
    def abandoned(self) -> Tuple[str, ...]:
        return tuple(o.entry_id for o in self.outcomes
                     if o.decision == DECISION_ABANDONED)

    def __len__(self) -> int:
        return len(self.outcomes)


@dataclass(frozen=True)
class PurgeReport:
    """一次 ``purge_finished`` 的显式账目：删了哪些、留了多少。

    ``removed_ids`` 按删除前的 ``seq`` 升序给出；``kept_finished`` 是
    ``keep_last`` 要求保留的终态条目数。空报告表示「没有可清理的终态条目」，
    也照样返回，不靠异常表达业务结论。
    """

    removed_ids: Tuple[str, ...] = ()
    kept_finished: int = 0

    @property
    def removed_count(self) -> int:
        return len(self.removed_ids)

    def __len__(self) -> int:
        return len(self.removed_ids)


@dataclass
class _Entry:
    """队列内部可变条目；对外只会以冻结的 :class:`TaskEntry` 输出。"""

    entry_id: str
    seq: int
    priority: int
    task: str
    dedupe_key: Optional[str]
    state: str = STATE_QUEUED
    lease_expiries: int = 0
    owner: str = ""
    lease_expires_at_ms: int = 0
    reason: str = ""
    created_ms: int = 0
    updated_ms: int = 0
    events: List[TaskEvent] = field(default_factory=list)


# ── 参数校验 ──────────────────────────────────────────────────

def _require_int(field_name: str, value: Any, *, minimum: Optional[int] = None,
                 maximum: Optional[int] = None) -> int:
    """严格整数校验（``bool`` 不算整数）；越界显式报错。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TaskQueueConfigError(field_name, value, "an integer")
    if minimum is not None and value < minimum:
        raise TaskQueueConfigError(field_name, value, ">= %d" % minimum)
    if maximum is not None and value > maximum:
        raise TaskQueueConfigError(field_name, value, "<= %d" % maximum)
    return int(value)


def _require_capacity(value: Any) -> Optional[int]:
    """``None`` = 不限；非负整数 = 硬上限；其余一律报错。"""
    if value is None:
        return None
    return _require_int("capacity", value, minimum=0)


def _require_dedupe_key(value: Any) -> Optional[str]:
    """``None`` = 不去重；非空字符串 = 键；空串/非字符串显式报错。"""
    if value is None:
        return None
    if not isinstance(value, str) or value == "":
        raise InvalidDedupeKey(value)
    return value


def _require_owner(value: Any) -> str:
    """设备 id：非空字符串（去首尾空白后仍须非空）。"""
    if not isinstance(value, str):
        raise TaskQueueConfigError("owner", value, "a non-empty string")
    text = value.strip()
    if not text:
        raise TaskQueueConfigError("owner", value, "a non-empty string")
    return text


def _require_task(value: Any) -> str:
    if not isinstance(value, str):
        raise TaskQueueConfigError("task", value, "a string")
    return value


# ── 队列 ──────────────────────────────────────────────────────

class TaskQueue:
    """跨设备待办队列（四态 + 租约 + 幂等 + 有界）；**非线程安全**。

    参数
    ----
    capacity : Optional[int]
        ``None`` 不限；非负整数为硬上限。满了抛 :class:`QueueFull`。
        容量按**当前保留的全部条目**计（含 ``DONE`` / ``FAILED``）。长跑撞满
        时用 :meth:`purge_finished` 显式清理，不会自动淘汰。
    max_lease_expiries : int
        允许的最大租约过期次数（``>= 1``）。租约过期时先算
        ``next_expiry = lease_expiries + 1``：不超过上限就 ``requeued`` 并把
        ``lease_expiries`` 前进到 ``next_expiry``；超过上限就 ``abandoned``
        进 ``FAILED``（``reason=attempts_exhausted``）。

    并发
    ----
    非线程安全、非协程安全。``claim_next`` 是「扫描 + 改状态」两步，调用方
    必须串行化；本类不加锁，见模块 docstring。
    """

    def __init__(self, capacity: Optional[int] = None, *,
                 max_lease_expiries: int = 3) -> None:
        self._capacity = _require_capacity(capacity)
        self._max_lease_expiries = _require_int(
            "max_lease_expiries", max_lease_expiries, minimum=1)
        self._entries: Dict[str, _Entry] = {}
        self._dedupe: Dict[str, str] = {}
        self._next_seq = FIRST_SEQ

    # ── 只读属性与读接口 ──
    @property
    def capacity(self) -> Optional[int]:
        return self._capacity

    @property
    def max_lease_expiries(self) -> int:
        return self._max_lease_expiries

    @property
    def active_count(self) -> int:
        """QUEUED + RUNNING 的条目数（活跃压力）。"""
        return sum(1 for e in self._entries.values()
                   if e.state in (STATE_QUEUED, STATE_RUNNING))

    @property
    def finished_count(self) -> int:
        """DONE + FAILED 的条目数（历史压力）。"""
        return sum(1 for e in self._entries.values()
                   if e.state in (STATE_DONE, STATE_FAILED))

    def __len__(self) -> int:
        return len(self._entries)

    def _snapshot(self, entry: _Entry) -> TaskEntry:
        """内部条目 -> 冻结快照（事件转元组，保留原事件对象）。"""
        return TaskEntry(
            entry_id=entry.entry_id,
            seq=entry.seq,
            priority=entry.priority,
            task=entry.task,
            dedupe_key=entry.dedupe_key,
            state=entry.state,
            lease_expiries=entry.lease_expiries,
            owner=entry.owner,
            lease_expires_at_ms=entry.lease_expires_at_ms,
            reason=entry.reason,
            created_ms=entry.created_ms,
            updated_ms=entry.updated_ms,
            events=tuple(entry.events),
        )

    def _order(self) -> List[_Entry]:
        """出队顺序：优先级数值大者先，同级按 ``seq`` 升序（显式排序）。"""
        return sorted(self._entries.values(),
                      key=lambda e: (-e.priority, e.seq))

    def get(self, entry_id: str) -> Optional[TaskEntry]:
        """按 id 取快照；不存在返回 ``None``。"""
        entry = self._entries.get(str(entry_id or ""))
        return None if entry is None else self._snapshot(entry)

    def entries(self) -> Tuple[TaskEntry, ...]:
        """全部条目快照，按入队 ``seq`` 升序。"""
        ordered = sorted(self._entries.values(), key=lambda e: e.seq)
        return tuple(self._snapshot(e) for e in ordered)

    def snapshot(self, *, state: Optional[str] = None) -> Tuple[TaskEntry, ...]:
        """全部条目快照；``state`` 给定时只返回该状态。"""
        entries = self.entries()
        if state is None:
            return entries
        return tuple(e for e in entries if e.state == state)

    # ── 入队 ──
    def enqueue(self, task: str, *, priority: int = 0,
                dedupe_key: Optional[str] = None,
                now_ms: int) -> EnqueueOutcome:
        """入队一条任务；同 ``dedupe_key`` 重复入队返回既有条目。

        ``now_ms`` 必须由调用方传入（本模块不读时钟）。
        """
        text = _require_task(task)
        prio = _require_int("priority", priority)
        key = _require_dedupe_key(dedupe_key)
        moment = _require_int("now_ms", now_ms, minimum=0)
        if key is not None:
            existing_id = self._dedupe.get(key)
            if existing_id is not None and existing_id in self._entries:
                snapshot = self._snapshot(self._entries[existing_id])
                return EnqueueOutcome(entry=snapshot, created=False,
                                      merged=True)
        if self._capacity is not None and len(self._entries) >= self._capacity:
            raise QueueFull(len(self._entries), self._capacity)
        seq = self._next_seq
        self._next_seq += 1
        entry = _Entry(entry_id="tq-%d" % seq, seq=seq, priority=prio,
                       task=text, dedupe_key=key, created_ms=moment,
                       updated_ms=moment)
        self._entries[entry.entry_id] = entry
        if key is not None:
            self._dedupe[key] = entry.entry_id
        return EnqueueOutcome(entry=self._snapshot(entry), created=True,
                              merged=False)

    # ── 认领（租约） ──
    def _transition(self, entry: _Entry, *, op: str, state: str, now_ms: int,
                    lease_expiries: int, owner: str = "",
                    expires_at_ms: int = 0, reason: str = "",
                    event_owner: Optional[str] = None,
                    event_expires_at_ms: Optional[int] = None) -> None:
        """落一次状态转移：先改字段，再追加一条冻结事件。

        ``event_owner`` / ``event_expires_at_ms`` 用于 requeue / abandon：
        条目本身要清空租约，但事件应保留「刚过期的那份租约」是谁的、
        何时到期。不给则事件字段与条目新字段一致。
        """
        entry.state = state
        entry.lease_expiries = lease_expiries
        entry.owner = owner
        entry.lease_expires_at_ms = expires_at_ms
        entry.reason = reason
        entry.updated_ms = now_ms
        entry.events.append(TaskEvent(
            index=len(entry.events) + 1, op=op, state=state, ts_ms=now_ms,
            lease_expiries=lease_expiries,
            owner=owner if event_owner is None else str(event_owner),
            expires_at_ms=(expires_at_ms if event_expires_at_ms is None
                           else int(event_expires_at_ms)),
            reason=reason))

    def lease(self, entry_id: str, owner: str, *, now_ms: int,
              ttl_ms: int) -> TaskEntry:
        """指定条目认领：QUEUED -> RUNNING，租约到期 = ``now_ms + ttl_ms``。"""
        eid = str(entry_id or "")
        who = _require_owner(owner)
        moment = _require_int("now_ms", now_ms, minimum=0)
        ttl = _require_int("ttl_ms", ttl_ms, minimum=1)
        entry = self._entries.get(eid)
        if entry is None:
            raise LeaseConflict(eid, "", "lease")
        if entry.state != STATE_QUEUED:
            raise LeaseConflict(eid, entry.state, "lease")
        self._transition(entry, op="lease", state=STATE_RUNNING,
                         now_ms=moment, lease_expiries=entry.lease_expiries,
                         owner=who, expires_at_ms=moment + ttl)
        return self._snapshot(entry)

    def claim_next(self, owner: str, *, now_ms: int,
                   ttl_ms: int) -> Optional[TaskEntry]:
        """按 ``(-priority, seq)`` 领走队首 QUEUED 条目；空队列返回 ``None``。"""
        who = _require_owner(owner)
        moment = _require_int("now_ms", now_ms, minimum=0)
        ttl = _require_int("ttl_ms", ttl_ms, minimum=1)
        for entry in self._order():
            if entry.state == STATE_QUEUED:
                self._transition(
                    entry, op="lease", state=STATE_RUNNING, now_ms=moment,
                    lease_expiries=entry.lease_expiries, owner=who,
                    expires_at_ms=moment + ttl)
                return self._snapshot(entry)
        return None

    # ── 收尾 ──
    def complete(self, entry_id: str, *, now_ms: int) -> TaskEntry:
        """RUNNING -> DONE；清空租约。"""
        return self._finish(entry_id, now_ms=now_ms, state=STATE_DONE,
                            op="complete", reason="")

    def fail(self, entry_id: str, *, now_ms: int,
             reason: str = REASON_FAILED) -> TaskEntry:
        """RUNNING -> FAILED；``reason`` 默认 ``failed``。"""
        return self._finish(entry_id, now_ms=now_ms, state=STATE_FAILED,
                            op="fail", reason=str(reason or REASON_FAILED))

    def _finish(self, entry_id: str, *, now_ms: int, state: str, op: str,
                reason: str) -> TaskEntry:
        eid = str(entry_id or "")
        moment = _require_int("now_ms", now_ms, minimum=0)
        entry = self._entries.get(eid)
        if entry is None:
            raise LeaseConflict(eid, "", op)
        if entry.state != STATE_RUNNING:
            raise LeaseConflict(eid, entry.state, op)
        self._transition(entry, op=op, state=state, now_ms=moment,
                         lease_expiries=entry.lease_expiries, reason=reason)
        return self._snapshot(entry)

    # ── 过期扫描：requeued / abandoned 两分 ──
    def expire_leases(self, *, now_ms: int) -> ExpireReport:
        """扫描全部 RUNNING 租约，把已到期的逐条转为 requeued / abandoned。

        判定只看 ``lease_expiries`` 是否将越过 ``max_lease_expiries``，不看
        剩余时长；每条过期租约都会出现在返回报告里，绝不静默丢弃。
        """
        moment = _require_int("now_ms", now_ms, minimum=0)
        outcomes: List[ExpireOutcome] = []
        for entry in self._order():
            if entry.state != STATE_RUNNING:
                continue
            if entry.lease_expires_at_ms > moment:
                continue
            lease_owner = entry.owner
            lease_expires = entry.lease_expires_at_ms
            next_expiry = entry.lease_expiries + 1
            if next_expiry > self._max_lease_expiries:
                self._transition(
                    entry, op="abandon", state=STATE_FAILED, now_ms=moment,
                    lease_expiries=next_expiry,
                    reason=REASON_ATTEMPTS_EXHAUSTED,
                    event_owner=lease_owner,
                    event_expires_at_ms=lease_expires)
                decision = DECISION_ABANDONED
            else:
                self._transition(
                    entry, op="requeue", state=STATE_QUEUED, now_ms=moment,
                    lease_expiries=next_expiry, event_owner=lease_owner,
                    event_expires_at_ms=lease_expires)
                decision = DECISION_REQUEUED
            outcomes.append(ExpireOutcome(
                entry_id=entry.entry_id, decision=decision,
                owner=lease_owner, expires_at_ms=lease_expires,
                checked_at_ms=moment, lease_expiries=entry.lease_expiries,
                state=entry.state, reason=entry.reason))
        return ExpireReport(outcomes=tuple(outcomes), checked_at_ms=moment)

    # ── 显式清理：长跑的容量出路（绝不静默） ──
    def purge_finished(self, *, keep_last: int = 0) -> PurgeReport:
        """显式删除终态条目（DONE / FAILED），返回删了哪些、留了多少。

        只动终态；``QUEUED`` / ``RUNNING`` 一律不碰。``keep_last`` 保留最近
        N 条终态供审计（按 ``seq`` 由新到旧），其余从最旧开始删除。``0`` 是
        合法边界值（全删）；``None`` 非法，抛 :class:`TaskQueueConfigError`
        ——「忘了传」与「要求全删」后果相似但意图不同，不替调用方合并。删除会
        释放对应 ``dedupe_key``（之后同 key 入队视为新任务）。本方法**从不**
        自动触发、也从不静默淘汰，调用方拿 ``removed_ids`` 自己记账。
        """
        keep = _require_int("keep_last", keep_last, minimum=0)
        finished = [e for e in self._entries.values()
                    if e.state in (STATE_DONE, STATE_FAILED)]
        finished.sort(key=lambda e: e.seq)
        drop_count = len(finished) - keep
        doomed = finished[:drop_count] if drop_count > 0 else []
        removed: List[str] = []
        for entry in doomed:
            removed.append(entry.entry_id)
            del self._entries[entry.entry_id]
            key = entry.dedupe_key
            if key is not None and self._dedupe.get(key) == entry.entry_id:
                del self._dedupe[key]
        return PurgeReport(removed_ids=tuple(removed),
                           kept_finished=min(keep, len(finished)))
