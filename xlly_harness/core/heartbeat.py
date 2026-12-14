# -*- coding: utf-8 -*-
"""设备心跳台账：判断「哪台设备还活着」，并且只在确认时判死。

为什么需要
----------
分布式派发前必须先回答「这台还活着吗」。判错的代价是双向的：

* **误判死**：一台正常工作的云服务器被踢出集群，任务被重排、复算、重复写入；
* **误判活**：任务被派给一台已经合盖的笔记本，卡在「等一个不会回来的节点」。

所以本模块只做判定，不做派发；所有结论都带证据（``seq`` / ``seen_at`` /
``age_ms`` / ``missed`` / ``notes``），调用方可以复核，而不是拿一个布尔值去赌。

四态：UNKNOWN 与 DEAD 必须分开
------------------------------
=========================  ==========================================
``ALIVE``                  最近一次心跳仍在容忍期内
``STALE``                  已超期，但还没到判死的丢失次数
``DEAD``                   连续丢失次数达到 ``dead_after_misses``，确认不在了
``UNKNOWN``                **从未收到过**该设备的心跳
=========================  ==========================================

``UNKNOWN`` 是**信息缺口**（不知道），``DEAD`` 是**结论**（确认不在了）。
两者处置相反：``UNKNOWN`` 通常意味着「设备刚加入名册 / 心跳通道还没打通」，
应去排查通道；``DEAD`` 才意味着「这台确实不在了」，应摘除并重排任务。
把二者合成一个「不活着」会让刚上线的设备被误摘，也会让死设备一直占着名册。
本模块用两个不同的字符串常量、不同的 ``age_ms``（``None`` vs 整数）以及
``notes`` 里的 ``never_seen`` 三重区分，测试有成对断言锁定。

丢失次数怎么算（不许单次丢包判死）
----------------------------------
判定用**距上次心跳的间隔**，不用「绝对时刻早晚」——后者会把一台时钟慢了几秒
的健康机器当成失联。设心跳周期 ``interval_ms``，则

``missed = age_ms // interval_ms``

即「过去了几个完整的周期」。``STALE`` 与 ``DEAD`` 的阈值都以**丢失次数**计：

* ``missed >= dead_after_misses``  → ``DEAD``（先判死，因为 dead 更严重）
* ``missed >= stale_after_misses`` → ``STALE``
* 其余                              → ``ALIVE``

两个阈值都**必须显式传入**（关键字参数、无默认值）：漏传是 ``TypeError``，
传 ``None`` 是带 ``code="invalid_threshold"`` 的配置错误。并且要求
``stale_after_misses < dead_after_misses``——若两者相等或倒挂，``STALE``
就永远不可达（刚超期就直接判死），这属于配置错误而不是运行时结论，
因此构造时立即拒绝（``code="invalid_threshold_order"``）。
两个阈值还都要求 ``>= 1``，所以 ``dead_after_misses >= 2``：单次丢包最多
落到 ``STALE``，绝不会判死。

时钟漂移与「来自未来的心跳」
----------------------------
``heartbeat.seen_at`` 由对端产生，``now`` 由本机调用方传入，两端时钟不可能
严格一致。若算出负间隔（``now < seen_at``，对端时钟略快），本模块**不静默
夹成 0**：``age_ms`` 如实保留负值（例如 ``-5000`` 表示心跳来自 5 秒后的
未来），并记 ``notes=("clock_skew",)``。只有丢失次数用
``max(0, age_ms) // interval_ms`` 计算，因此状态不劣于 ``ALIVE``、不会误判
``DEAD``。把 ``age_ms`` 直接输出 0 会让「两台机器时间不一致」看起来像
「刚刚发过心跳」，后续所有判定都建立在错误前提上；所以负值必须可见。

本模块**不新增第五态**：四态是硬契约，时钟偏差只用 ``age_ms`` 的符号
（负值 = 超前，绝对值 = 超前毫秒数）与 ``notes`` 两个信号表达，不挤占状态
枚举。也**不另设「偏移量」字段**：那只是 ``-age_ms`` 换了个名字，读者会误
以为它经过估计或校正；超前量随时可由 ``max(0, -age_ms)`` 还原。

``interval_ms`` 的语义与来由（契约外参数备案）
----------------------------------------------
任务契约只给了「丢失次数」阈值，但判定读的是「时间间隔」，两者之间必须有
一个「预期每隔多久发一次心跳」——这就是 ``interval_ms``。它**不是**拍出来
的默认值：无默认、必填（漏传 ``TypeError``、``None`` → ``invalid_interval``），
模块内不存在 2/3 之类的未标定经验数字。判据等价于

* ``age_ms >= dead_after_misses × interval_ms``  → ``DEAD``
* ``age_ms >= stale_after_misses × interval_ms`` → ``STALE``

其中 ``N`` 就是调用方传入的 ``dead_after_misses``，本模块不替调用方选值、
也不为其背书。调用方若用 2 或 3，那是调用方的未标定经验值，可随时覆盖。

与 ``device_clock`` 的分工
--------------------------
本模块假设 ``now`` 来自**单调可信的本地时钟**（或已按 ``device_clock`` 的
``offset_ms`` 校正到同一时间轴），只做「间隔是否超过 N 个周期」的粗判，
**不实现时钟不确定度**：不接收 ``uncertainty_ms``，不给 ``ordering`` 结论。
跨设备墙钟排序、偏移估计、``uncertainty_ms=None`` 的「不知道偏多少」一律
归 :mod:`xlly_harness.core.device_clock`。若要带不确定度地判断两台设备的
先后，先用 ``device_clock.compare_observations``，再把校正后的 ``seen_at``
喂给本模块。``age_ms`` 的负值只是「对端读数比本机 ``now`` 靠后」这一**观测
事实**，不是偏移估计、更不是校准值：它**不能**回填给 ``offset_ms``，也不能
据它断言两台设备「谁先谁后」。

乱序与重复：旧包不许冲掉新记录
------------------------------
每条心跳带 ``device`` / ``seen_at`` / ``seq``。同一设备的 ``seq`` 必须**严格
递增**；收到 ``seq <= 已存 seq`` 的心跳时：

1. 记 ``duplicate_or_reordered``；
2. **保留原记录**（``seen_at`` / ``seq`` 都不动）；
3. ``Observation.accepted`` 为 ``False``，但 ``state`` 仍按**原记录**照常判定。

这一点很关键：一个延迟很久的旧包（``seq`` 小、``seen_at`` 新）如果直接覆盖，
会把已经 ``STALE`` 的设备伪装成「刚刚还在」。旧包的 ``seen_at`` 一律不采信。

时间由调用方传入
----------------
本模块**不 import time**（测试用 AST 断言），也不调用 ``datetime.now()``。
``now`` 是必填的整数毫秒；缺失或 ``None`` 抛 ``TypeError``，绝不默认成
「当前时间」——那会让测试与重放失去确定性，也会掩盖调用方忘记传时钟的 bug。
间隔一律用整数毫秒计算（整数除法），模块内**没有 round()** 调用。

数据模型
--------
* :class:`Heartbeat`：一条心跳（``device`` / ``seen_at`` / ``seq``），不可变；
* :class:`DeviceStatus`：某设备在 ``now`` 时刻的判定结果；``UNKNOWN`` 时
  ``age_ms`` / ``missed`` 都是 ``None``，**不是 0**（0 会被读成「刚刚还在」）。
  ``age_ms`` 是有符号间隔：负值表示心跳来自未来（绝对值即超前毫秒数），
  此时 ``missed`` 仍为 0、``notes`` 带 ``clock_skew``；不另设偏移量字段，
  避免同一个数字换名后被人当成校准值；
* :class:`Observation`：``observe`` 的返回值，说明这条心跳是否被采纳以及
  采纳后的状态。被拒绝时 ``seq`` / ``seen_at`` 回吐的是**已存记录**的值，
  调用方看到的是权威数据，而不是被丢弃的入参。

``snapshot(now=...)`` 按 ``device`` 字典序输出全部已知设备（已登记 + 已观测），
每条带状态与 ``age_ms``；这是界面 / 派发侧唯一需要消费的汇总入口。

多语言（词条块随交付，不改既有 i18n 文件）
------------------------------------------
本模块只产出稳定 key（``heartbeat.*``）与翻译块 :data:`MESSAGE_TEXTS`
（10 个预设语种，占位符跨语种一致，测试逐 key 校验）。按「只新建两个文件、
不改任何既有文件」的硬约束，词条块**暂存在本模块内**；集成方整块搬进
``xlly_harness/i18n.py`` 与 ``i18n_data/*.py`` 即可，调用点不用改。
取词函数 :func:`render_message` 的第一个形参是**位置-only**（``/``）且名为
``message_key``，调用方可以放心用 ``key=`` / ``field=`` 等关键字传格式化
参数，不会撞出 ``TypeError: got multiple values for argument 'key'``。

线程安全承诺（只覆盖进程内单实例）
----------------------------------
``HeartbeatTracker`` 内部有一把 ``threading.Lock``（``__init__`` 里创建），
保护的是**同一进程内多个线程共享同一个 tracker 实例**时的读写一致性：

* 写入口 ``register`` / ``observe``：「读旧记录 → 判 ``seq`` → 写新记录 →
  计算判定」整段在锁内，不会出现两个线程同时判同一设备、后写的把先写的
  覆盖掉；
* 读入口 ``status`` / ``devices`` / ``last_seen`` / ``snapshot``：「取记录 +
  计算判定」也在锁内，``snapshot`` 因此是**同一时刻的一致快照**，不是逐设备
  的多次读拼接。

本类用的是**非重入** ``Lock``：持锁路径内只允许调用**不取锁的私有函数**
（``_state_for`` 等）。要在 ``observe`` / ``snapshot`` 里复用别的判定逻辑，
先把逻辑拆成无锁私有函数再调用；**不要**在锁体内改调 ``self.status(...)`` /
``self.snapshot(...)`` / ``self.observe(...)``——那会在已持有的锁上再取一次，
永久挂死，且这种死锁在单线程测试里一调就挂、跑不到断言。测试用 AST 断言
把这条钉死（锁体内出现六个取锁入口任一即失败），并带负向对照证明检查器
本身会报红。

``threading`` 不是遗留 import：没有这把锁，「线程安全」就是空话。边界同样
必须说清，它**不承诺**：

* **跨进程**：两个进程各持一个 tracker，锁互不可见，需上层用共享存储或
  单写者模型解决；
* **跨设备**：心跳到达顺序与 ``seen_at`` 先后无关，模块只按 ``seq`` 拒旧包，
  不做网络层排序；
* **``now`` 的正确性**：锁不校验调用方时钟，时钟问题归 ``device_clock``；
* **结论单调**：同一 ``now`` 下同一设备结果稳定，但 ``now`` 变化或有新心跳
  到达后结论可以合法改变（``ALIVE`` → ``STALE`` → ``DEAD``）。

边界
----
零第三方依赖；不做 ``os.name`` / ``sys.platform`` 分支；不写盘、不联网、
不派发、不调用 ``run_agent``。

预算
----
受 ``tests/code_budget_test.py`` 的「单文件 ≤1200 行、单函数 ≤120 行」约束；
新增逻辑请另起函数，不要靠删注释或压空行腾额度。
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

__all__ = [
    "STATE_ALIVE",
    "STATE_STALE",
    "STATE_DEAD",
    "STATE_UNKNOWN",
    "STATES",
    "NOTE_CLOCK_SKEW",
    "NOTE_DUPLICATE_OR_REORDERED",
    "NOTE_NEVER_SEEN",
    "NOTES",
    "SUPPORTED_LANGS",
    "DEFAULT_LANG",
    "MESSAGE_TEXTS",
    "CODE_INVALID_INTERVAL",
    "CODE_INVALID_THRESHOLD",
    "CODE_INVALID_THRESHOLD_ORDER",
    "CODE_INVALID_HEARTBEAT",
    "CODE_UNKNOWN_STATE",
    "HeartbeatError",
    "HeartbeatConfigError",
    "HeartbeatRecordError",
    "Heartbeat",
    "DeviceStatus",
    "Observation",
    "HeartbeatTracker",
    "render_message",
    "state_label",
    "note_text",
]

#: 四态（稳定字符串，直接进 ``DeviceStatus.state`` / ``Observation.state``）。
STATE_ALIVE = "alive"
STATE_STALE = "stale"
STATE_DEAD = "dead"
STATE_UNKNOWN = "unknown"
STATES = (STATE_ALIVE, STATE_STALE, STATE_DEAD, STATE_UNKNOWN)

#: 提示码（稳定字符串，进 ``DeviceStatus.notes``；展示时经 :func:`note_text`）。
NOTE_CLOCK_SKEW = "clock_skew"
NOTE_DUPLICATE_OR_REORDERED = "duplicate_or_reordered"
NOTE_NEVER_SEEN = "never_seen"
NOTES = (NOTE_CLOCK_SKEW, NOTE_DUPLICATE_OR_REORDERED, NOTE_NEVER_SEEN)

#: 配置 / 记录错误码（调用方按码分支，不解析文本）。
CODE_INVALID_INTERVAL = "invalid_interval"
CODE_INVALID_THRESHOLD = "invalid_threshold"
CODE_INVALID_THRESHOLD_ORDER = "invalid_threshold_order"
CODE_INVALID_HEARTBEAT = "invalid_heartbeat"
CODE_UNKNOWN_STATE = "unknown_state"

#: 预设语种；与 ``xlly_harness.i18n.LANGS`` 保持一致。
SUPPORTED_LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")
DEFAULT_LANG = "zh"

#: 词条块：key -> {语种: 文案}。占位符跨语种必须完全一致（测试逐 key 校验）。
MESSAGE_TEXTS: Dict[str, Dict[str, str]] = {
    "heartbeat.state.alive": {
        "zh": "在线",
        "en": "alive",
        "ja": "オンライン",
        "ko": "온라인",
        "es": "activo",
        "fr": "actif",
        "de": "aktiv",
        "ru": "на связи",
        "pt": "ativo",
        "zh-TW": "線上",
    },
    "heartbeat.state.stale": {
        "zh": "迟滞（超期未判死）",
        "en": "stale (overdue, not yet dead)",
        "ja": "停滞（期限切れ・未失联）",
        "ko": "지연(기한 초과, 미판정)",
        "es": "retrasado (vencido, aún no perdido)",
        "fr": "en retard (délai dépassé, pas encore perdu)",
        "de": "verzögert (überfällig, noch nicht verloren)",
        "ru": "с задержкой (просрочено, ещё не потеряно)",
        "pt": "atrasado (vencido, ainda não perdido)",
        "zh-TW": "遲滯（超期未判死）",
    },
    "heartbeat.state.dead": {
        "zh": "失联（确认不在了）",
        "en": "dead (confirmed gone)",
        "ja": "途絶（不在を確認）",
        "ko": "끊김(부재 확인)",
        "es": "caído (ausencia confirmada)",
        "fr": "hors ligne (absence confirmée)",
        "de": "ausgefallen (Abwesenheit bestätigt)",
        "ru": "потерян (отсутствие подтверждено)",
        "pt": "perdido (ausência confirmada)",
        "zh-TW": "失聯（確認不在了）",
    },
    "heartbeat.state.unknown": {
        "zh": "未知（从未收到心跳）",
        "en": "unknown (no heartbeat yet)",
        "ja": "不明（心跳未受信）",
        "ko": "알 수 없음(하트비트 없음)",
        "es": "desconocido (sin latido aún)",
        "fr": "inconnu (aucun battement reçu)",
        "de": "unbekannt (noch kein Heartbeat)",
        "ru": "неизвестно (сигналов не было)",
        "pt": "desconhecido (sem batimento ainda)",
        "zh-TW": "未知（從未收到心跳）",
    },
    "heartbeat.note.clock_skew": {
        "zh": "对端时钟略快：间隔为负（心跳来自未来），丢失次数按 0 计，不据此判死",
        "en": "peer clock ahead: negative interval (heartbeat from the future), missed count treated as 0, never used to declare dead",
        "ja": "相手時計が進んでいる：間隔が負（未来からの心跳）、欠落回数は 0 として扱い、途絶判定には使わない",
        "ko": "상대 시계가 빠름: 간격이 음수(미래에서 온 하트비트), 누락 횟수는 0으로 처리하며 끊김 판정에 쓰지 않음",
        "es": "reloj del par adelantado: intervalo negativo (latido del futuro), las pérdidas cuentan como 0 y no implican caída",
        "fr": "horloge du pair en avance : intervalle négatif (battement venu du futur), les pertes comptent pour 0, sans conclure à une perte",
        "de": "Peer-Uhr voraus: negativer Abstand (Heartbeat aus der Zukunft), Fehlzählung als 0, kein Ausfall",
        "ru": "часы узла спешат: отрицательный интервал (сигнал из будущего), пропуски считаются нулевыми, это не потеря",
        "pt": "relógio do par adiantado: intervalo negativo (batimento do futuro), perdas contam como 0, sem perda",
        "zh-TW": "對端時鐘略快：間隔為負（心跳來自未來），丟失次數按 0 計，不據此判死",
    },
    "heartbeat.note.duplicate_or_reordered": {
        "zh": "序号未递增：丢弃该心跳，保留较新的记录",
        "en": "sequence did not increase: heartbeat dropped, newer record kept",
        "ja": "連番が増加していない：この心跳を破棄し、新しい記録を保持",
        "ko": "시퀀스가 증가하지 않음: 이 하트비트를 버리고 최신 기록 유지",
        "es": "la secuencia no aumentó: se descarta el latido y se conserva el registro más reciente",
        "fr": "séquence non croissante : battement ignoré, enregistrement plus récent conservé",
        "de": "Sequenz nicht gestiegen: Heartbeat verworfen, neuerer Datensatz bleibt",
        "ru": "номер не вырос: сигнал отброшен, более новая запись сохранена",
        "pt": "sequência não aumentou: batimento descartado, registro mais novo mantido",
        "zh-TW": "序號未遞增：丟棄該心跳，保留較新的記錄",
    },
    "heartbeat.note.never_seen": {
        "zh": "从未收到过心跳",
        "en": "no heartbeat received yet",
        "ja": "心跳をまだ受信していない",
        "ko": "아직 하트비트를 받지 못함",
        "es": "aún no se ha recibido ningún latido",
        "fr": "aucun battement reçu pour l'instant",
        "de": "noch kein Heartbeat empfangen",
        "ru": "сигналов ещё не было",
        "pt": "nenhum batimento recebido ainda",
        "zh-TW": "從未收到過心跳",
    },
    "heartbeat.error.invalid_threshold": {
        "zh": "阈值非法：{field}={value}（要求 {detail}）",
        "en": "invalid threshold: {field}={value} (requires {detail})",
        "ja": "しきい値が不正：{field}={value}（{detail} が必要）",
        "ko": "임계값이 잘못됨: {field}={value} ({detail} 필요)",
        "es": "umbral no válido: {field}={value} (requiere {detail})",
        "fr": "seuil invalide : {field}={value} ({detail} requis)",
        "de": "ungültiger Schwellenwert: {field}={value} ({detail} erforderlich)",
        "ru": "недопустимый порог: {field}={value} (требуется {detail})",
        "pt": "limite inválido: {field}={value} (requer {detail})",
        "zh-TW": "閾值非法：{field}={value}（要求 {detail}）",
    },
    "heartbeat.error.invalid_threshold_order": {
        "zh": "阈值顺序错误：stale_after_misses={stale} 必须小于 dead_after_misses={dead}，否则 STALE 态不可达",
        "en": "threshold order invalid: stale_after_misses={stale} must be less than dead_after_misses={dead}, otherwise STALE is unreachable",
        "ja": "しきい値の順序が不正：stale_after_misses={stale} は dead_after_misses={dead} より小さくなければならず、そうでないと STALE に到達できない",
        "ko": "임계값 순서 오류: stale_after_misses={stale}는 dead_after_misses={dead}보다 작아야 하며, 그렇지 않으면 STALE에 도달할 수 없음",
        "es": "orden de umbrales no válido: stale_after_misses={stale} debe ser menor que dead_after_misses={dead}; de lo contrario STALE es inalcanzable",
        "fr": "ordre de seuils invalide : stale_after_misses={stale} doit être inférieur à dead_after_misses={dead}, sinon STALE est inatteignable",
        "de": "Schwellenreihenfolge ungültig: stale_after_misses={stale} muss kleiner als dead_after_misses={dead} sein, sonst ist STALE unerreichbar",
        "ru": "неверный порядок порогов: stale_after_misses={stale} должен быть меньше dead_after_misses={dead}, иначе STALE недостижим",
        "pt": "ordem de limites inválida: stale_after_misses={stale} deve ser menor que dead_after_misses={dead}, senão STALE é inalcançável",
        "zh-TW": "閾值順序錯誤：stale_after_misses={stale} 必須小於 dead_after_misses={dead}，否則 STALE 態不可達",
    },
    "heartbeat.error.invalid_interval": {
        "zh": "心跳周期非法：{value}（需为正整数毫秒）",
        "en": "invalid heartbeat interval: {value} (must be a positive integer in ms)",
        "ja": "心跳間隔が不正：{value}（正の整数ミリ秒が必要）",
        "ko": "하트비트 간격 오류: {value} (양의 정수 밀리초 필요)",
        "es": "intervalo de latido no válido: {value} (entero positivo en ms)",
        "fr": "intervalle de battement invalide : {value} (entier positif en ms)",
        "de": "ungültiges Heartbeat-Intervall: {value} (positive ganze Zahl in ms)",
        "ru": "недопустимый интервал: {value} (положительное целое число мс)",
        "pt": "intervalo de batimento inválido: {value} (inteiro positivo em ms)",
        "zh-TW": "心跳週期非法：{value}（需為正整數毫秒）",
    },
    "heartbeat.error.invalid_heartbeat": {
        "zh": "心跳字段非法：{field}={value}（要求 {detail}）",
        "en": "invalid heartbeat field: {field}={value} (requires {detail})",
        "ja": "心跳フィールドが不正：{field}={value}（{detail} が必要）",
        "ko": "하트비트 필드 오류: {field}={value} ({detail} 필요)",
        "es": "campo de latido no válido: {field}={value} (requiere {detail})",
        "fr": "champ de battement invalide : {field}={value} ({detail} requis)",
        "de": "ungültiges Heartbeat-Feld: {field}={value} ({detail} erforderlich)",
        "ru": "недопустимое поле сигнала: {field}={value} (требуется {detail})",
        "pt": "campo de batimento inválido: {field}={value} (requer {detail})",
        "zh-TW": "心跳欄位非法：{field}={value}（要求 {detail}）",
    },
    "heartbeat.error.now": {
        "zh": "now 必须由调用方传入整数毫秒，收到 {value}",
        "en": "now must be an integer in milliseconds supplied by the caller; got {value}",
        "ja": "now は呼び出し元が整数ミリ秒で渡す必要があります（受信値 {value}）",
        "ko": "now는 호출자가 정수 밀리초로 전달해야 합니다(받은 값 {value})",
        "es": "now debe ser un entero en milisegundos proporcionado por el llamante; se recibió {value}",
        "fr": "now doit être un entier en millisecondes fourni par l'appelant ; reçu {value}",
        "de": "now muss vom Aufrufer als ganze Zahl in ms übergeben werden; erhalten {value}",
        "ru": "now должен передаваться вызывающим как целое число мс; получено {value}",
        "pt": "now deve ser um inteiro em milissegundos fornecido pelo chamador; recebido {value}",
        "zh-TW": "now 必須由呼叫方傳入整數毫秒，收到 {value}",
    },
    "heartbeat.error.unknown_state": {
        "zh": "未知设备状态：{value}",
        "en": "unknown device state: {value}",
        "ja": "不明なデバイス状態：{value}",
        "ko": "알 수 없는 장치 상태: {value}",
        "es": "estado de dispositivo desconocido: {value}",
        "fr": "état d'appareil inconnu : {value}",
        "de": "unbekannter Gerätezustand: {value}",
        "ru": "неизвестное состояние устройства: {value}",
        "pt": "estado de dispositivo desconhecido: {value}",
        "zh-TW": "未知裝置狀態：{value}",
    },
}


# ── 取词 ──────────────────────────────────────────────────────────

def _current_lang() -> str:
    """当前界面语言；i18n 底座不可用或取值异常时回落到 ``zh``。"""
    try:
        from ..i18n import current as _current

        lang = _current()
    except Exception:  # noqa: BLE001  （取词失败不能阻断存活判定）
        return DEFAULT_LANG
    return lang if lang in SUPPORTED_LANGS else DEFAULT_LANG


def render_message(message_key: str, /, *, lang: Optional[str] = None,
                   **params: Any) -> str:
    """按 key 取词并格式化。

    第一个形参是**位置-only**（``/``）且名为 ``message_key``：调用方可以放心
    用 ``key=`` / ``field=`` 等关键字传格式化参数，不会撞上形参名（本项目已
    两次踩过 ``TypeError: got multiple values for argument 'key'``）。

    显式给 ``lang`` 时只查本模块的 :data:`MESSAGE_TEXTS`（确定性，供测试与
    离线环境）；未给时先问 i18n 底座，底座没有该 key（返回 key 本身）再回落
    本模块词条块。key 不存在时返回 key 本身，格式化失败时返回原文。
    """
    chosen = lang if lang in SUPPORTED_LANGS else None
    if chosen is None:
        try:
            from ..i18n import t as _translate

            got = _translate(message_key, **params)
            if got and got != message_key:
                return got
        except Exception:  # noqa: BLE001
            pass
        chosen = _current_lang()
    texts = MESSAGE_TEXTS.get(message_key)
    if not texts:
        return message_key
    text = texts.get(chosen) or texts.get(DEFAULT_LANG) or message_key
    if not params:
        return text
    try:
        return text.format(**params)
    except (KeyError, IndexError, ValueError):
        return text


def state_label(state: str, lang: Optional[str] = None) -> str:
    """状态码 → 人话；未知状态码是编程错误，显式报错而不是原样回吐。"""
    text = str(state or "")
    if text not in STATES:
        raise HeartbeatConfigError(
            render_message("heartbeat.error.unknown_state", lang=lang,
                           value=_short(state)),
            code=CODE_UNKNOWN_STATE, field="state", value=state)
    return render_message("heartbeat.state." + text, lang=lang)


def note_text(note: str, lang: Optional[str] = None) -> str:
    """提示码 → 人话；未登记的提示码原样返回（提示码可前向扩展）。"""
    text = str(note or "")
    if text not in NOTES:
        return text
    return render_message("heartbeat.note." + text, lang=lang)


# ── 异常 ──────────────────────────────────────────────────────────

class HeartbeatError(ValueError):
    """心跳台账错误基类。

    ``code`` 是稳定分支依据（见 ``CODE_*``），``field`` / ``value`` 指向
    出问题的入参与原值。文本只用于人读，调用方不应解析。
    """

    def __init__(self, message: str, *, code: str = "", field: str = "",
                 value: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.field = field
        self.value = value


class HeartbeatConfigError(HeartbeatError):
    """配置非法（阈值 / 周期 / 未知状态）；构造台账时或展示时抛出。"""


class HeartbeatRecordError(HeartbeatError):
    """心跳记录非法（``device`` / ``seen_at`` / ``seq`` 不合法）。

    脏记录**不静默丢弃**：静默丢弃会让对端以为心跳已送达，也会让本端把
    「收到过但读不懂」误当成「从未收到」（``UNKNOWN``）。所以显式报错。
    """


# ── 校验与小工具 ──────────────────────────────────────────────────

def _short(value: Any, limit: int = 48) -> str:
    """把任意值压成短文本，供错误 / 词条参数使用（不参与判定）。"""
    text = repr(value)
    if len(text) > limit:
        return text[:limit - 3] + "..."
    return text


def _invalid_heartbeat(field: str, value: Any, detail: str) -> HeartbeatRecordError:
    """构造心跳字段错误；``detail`` 用语言中性的表达式（如 ``int>=0``）。"""
    return HeartbeatRecordError(
        render_message("heartbeat.error.invalid_heartbeat", field=field,
                       value=_short(value), detail=detail),
        code=CODE_INVALID_HEARTBEAT, field=field, value=value)


def _invalid_threshold(field: str, value: Any) -> HeartbeatConfigError:
    """阈值非法（``None`` / 布尔 / 非整数 / ``<1``）。"""
    return HeartbeatConfigError(
        render_message("heartbeat.error.invalid_threshold", field=field,
                       value=_short(value), detail="int>=1"),
        code=CODE_INVALID_THRESHOLD, field=field, value=value)


def _require_device(value: Any) -> str:
    """设备 id：非空字符串（去首尾空白）；数字 id 会与字符串 id 撞车，故不收。"""
    if not isinstance(value, str) or not value.strip():
        raise _invalid_heartbeat("device", value, "non-empty str")
    return value.strip()


def _require_int(value: Any, field: str, minimum: int) -> int:
    """整数字段校验：``bool`` 不算整数（``True`` 不能被当成 1）。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise _invalid_heartbeat(field, value, "int>=%d" % minimum)
    return int(value)


def _require_now(now: Any) -> int:
    """``now`` 必填校验：``None`` / 布尔 / 非整数一律 ``TypeError``。

    这里刻意抛 ``TypeError`` 而不是台账自定义错误：漏传 / 传 ``None`` 是
    **调用方编程错误**，不是业务结论。本模块绝不自己取当前时间。
    """
    if isinstance(now, bool) or not isinstance(now, int):
        raise TypeError(render_message("heartbeat.error.now", value=_short(now)))
    return int(now)


def _merge_notes(first: Sequence[str], second: Sequence[str]) -> Tuple[str, ...]:
    """合并提示码并去重，保持首次出现顺序（结果可复现）。"""
    out = []
    for note in tuple(first) + tuple(second):
        if note not in out:
            out.append(note)
    return tuple(out)


# ── 数据模型 ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class Heartbeat:
    """一条心跳（不可变值对象）。

    ``seen_at`` 是**对端**记录的毫秒时间戳，``seq`` 是该设备自增序号。
    字段在构造时校验：``device`` 非空字符串、``seen_at`` / ``seq`` 非负整数。
    """

    device: str
    seen_at: int
    seq: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "device", _require_device(self.device))
        object.__setattr__(self, "seen_at", _require_int(self.seen_at, "seen_at", 0))
        object.__setattr__(self, "seq", _require_int(self.seq, "seq", 0))

    def to_dict(self) -> dict:
        """JSON 安全字典（跨设备传输用）。"""
        return {"device": self.device, "seen_at": int(self.seen_at),
                "seq": int(self.seq)}

    @classmethod
    def from_dict(cls, raw: Any) -> "Heartbeat":
        """容忍式反序列化：缺字段 / 脏类型交给 ``__post_init__`` 报错。"""
        data = raw if isinstance(raw, Mapping) else {}
        return cls(device=data.get("device"), seen_at=data.get("seen_at"),
                   seq=data.get("seq"))


@dataclass(frozen=True)
class DeviceStatus:
    """某设备在某一时刻的判定结果。

    ``UNKNOWN`` 时 ``seq`` / ``seen_at`` / ``age_ms`` / ``missed`` 全为
    ``None``：没有记录就没有间隔，**不能填 0**（0 表示「刚刚还在」）。
    ``DEAD`` 是有记录但丢失次数达标，字段都有值——这就是「信息缺口」与
    「结论」的数据层差别。

    ``age_ms`` 是**有符号**间隔 ``now - seen_at``：负值表示心跳来自未来，
    其绝对值就是超前毫秒数；此时 ``missed`` 仍为 0、状态仍为 ``ALIVE``、
    ``notes`` 带 ``clock_skew``。``age_ms == 0`` 只代表「恰好此刻收到」，
    与 ``None`` 不同。本类**不设** ``skew_ms`` 一类字段：它是 ``-age_ms``
    的换名重复，且容易被误读成「已校正的偏移量」。
    """

    device: str
    state: str
    seq: Optional[int] = None
    seen_at: Optional[int] = None
    age_ms: Optional[int] = None
    missed: Optional[int] = None
    notes: Tuple[str, ...] = ()

    def is_alive(self) -> bool:
        """是否 ``ALIVE``。"""
        return self.state == STATE_ALIVE

    def is_dead(self) -> bool:
        """是否 ``DEAD``（确认不在了）。"""
        return self.state == STATE_DEAD

    def is_unknown(self) -> bool:
        """是否 ``UNKNOWN``（从未收到心跳，属信息缺口）。"""
        return self.state == STATE_UNKNOWN

    def to_dict(self) -> dict:
        """JSON 安全字典；``age_ms`` 为 ``None`` 时原样保留 ``null``。"""
        return {
            "device": self.device,
            "state": self.state,
            "seq": self.seq,
            "seen_at": self.seen_at,
            "age_ms": self.age_ms,
            "missed": self.missed,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class Observation:
    """``observe`` 的返回值：这条心跳是否被采纳 + 采纳后的设备状态。

    被拒绝（``accepted is False``）时，``seq`` / ``seen_at`` / ``age_ms`` 等
    字段回吐的是**已存记录**（权威数据），不是被丢弃入参的值。
    """

    device: str
    accepted: bool
    state: str
    seq: Optional[int] = None
    seen_at: Optional[int] = None
    age_ms: Optional[int] = None
    missed: Optional[int] = None
    notes: Tuple[str, ...] = ()

    def to_dict(self) -> dict:
        """JSON 安全字典。"""
        return {
            "device": self.device,
            "accepted": bool(self.accepted),
            "state": self.state,
            "seq": self.seq,
            "seen_at": self.seen_at,
            "age_ms": self.age_ms,
            "missed": self.missed,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class _Record:
    """内部存储：只保留权威的 ``seen_at`` / ``seq``。"""

    seen_at: int
    seq: int


def _as_heartbeat(value: Any) -> Heartbeat:
    """接受 :class:`Heartbeat` 或映射；其余类型交给 ``from_dict`` 报错。"""
    if isinstance(value, Heartbeat):
        return value
    return Heartbeat.from_dict(value)


# ── 台账 ──────────────────────────────────────────────────────────

class HeartbeatTracker:
    """设备心跳台账：登记名册、收心跳、按调用方给的 ``now`` 判定四态。

    构造参数全部关键字传入：

    * ``interval_ms``：期望心跳周期（正整数毫秒），用于把间隔换算成丢失次数；
    * ``stale_after_misses``：丢失几次算 ``STALE``（正整数）；
    * ``dead_after_misses``：丢失几次算 ``DEAD``（正整数，且必须大于
      ``stale_after_misses``）；
    * ``devices``：初始名册（可选）。名册里的设备即使从未发心跳也会出现在
      ``snapshot`` 里，状态为 ``UNKNOWN``——这正是「登记了但还没上线」的语义。
    """

    def __init__(self, *, interval_ms: int, stale_after_misses: int,
                 dead_after_misses: int, devices: Sequence[str] = ()) -> None:
        if isinstance(interval_ms, bool) or not isinstance(interval_ms, int) \
                or interval_ms < 1:
            raise HeartbeatConfigError(
                render_message("heartbeat.error.invalid_interval",
                               value=_short(interval_ms)),
                code=CODE_INVALID_INTERVAL, field="interval_ms",
                value=interval_ms)
        self._interval_ms = int(interval_ms)
        self._stale_after = self._check_threshold(
            "stale_after_misses", stale_after_misses)
        self._dead_after = self._check_threshold(
            "dead_after_misses", dead_after_misses)
        if self._stale_after >= self._dead_after:
            raise HeartbeatConfigError(
                render_message("heartbeat.error.invalid_threshold_order",
                               stale=self._stale_after, dead=self._dead_after),
                code=CODE_INVALID_THRESHOLD_ORDER,
                field="stale_after_misses", value=self._stale_after)
        self._records: Dict[str, _Record] = {}
        self._registered: set = set()
        self._lock = threading.Lock()
        if isinstance(devices, str):
            # 字符串是可迭代的：若直接展开会注册成 a/l/p/h/a 五个设备。
            raise _invalid_heartbeat("devices", devices, "sequence of str")
        if devices:
            self.register(*devices)

    # -- 配置读数 --------------------------------------------------

    @property
    def interval_ms(self) -> int:
        """期望心跳周期（毫秒）。"""
        return self._interval_ms

    @property
    def stale_after_misses(self) -> int:
        """``STALE`` 阈值（丢失次数）。"""
        return self._stale_after

    @property
    def dead_after_misses(self) -> int:
        """``DEAD`` 阈值（丢失次数），恒大于 ``stale_after_misses``。"""
        return self._dead_after

    @staticmethod
    def _check_threshold(field: str, value: Any) -> int:
        """阈值校验：``None`` / 布尔 / 非整数 / ``<1`` 都是配置错误。"""
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise _invalid_threshold(field, value)
        return int(value)

    # -- 名册 ------------------------------------------------------

    def register(self, *devices: str) -> Tuple[str, ...]:
        """把设备加入名册，返回本次**新增**的 id（已存在的忽略）。"""
        checked = [_require_device(one) for one in devices]
        added = []
        with self._lock:
            for name in checked:
                if name not in self._registered:
                    self._registered.add(name)
                    added.append(name)
        return tuple(added)

    def devices(self) -> Tuple[str, ...]:
        """全部已知设备（名册 ∪ 已观测），按 id 字典序。"""
        with self._lock:
            known = set(self._registered) | set(self._records)
        return tuple(sorted(known))

    def last_seen(self, device: str) -> Optional[int]:
        """该设备最近一次**被采纳**的 ``seen_at``；无记录返回 ``None``。"""
        name = _require_device(device)
        with self._lock:
            record = self._records.get(name)
        return None if record is None else int(record.seen_at)

    # -- 判定 ------------------------------------------------------

    def _state_for(self, record: Optional[_Record], now: int) -> Tuple[
            str, Optional[int], Optional[int], Tuple[str, ...]]:
        """按已存记录与 ``now`` 给出 ``(state, age_ms, missed, notes)``。

        ``age_ms`` **保留符号**（负值 = 心跳来自未来），不静默夹 0；只有
        ``missed`` 用非负间隔计算，所以时钟超前不会把设备判死。「超前多少」
        不另设字段——它就是 ``-age_ms``，调用方需要时自行取反即可。
        """
        if record is None:
            return STATE_UNKNOWN, None, None, (NOTE_NEVER_SEEN,)
        age = now - record.seen_at
        notes = []
        if age < 0:
            notes.append(NOTE_CLOCK_SKEW)
        judged_age = age if age > 0 else 0
        missed = judged_age // self._interval_ms
        if missed >= self._dead_after:
            state = STATE_DEAD
        elif missed >= self._stale_after:
            state = STATE_STALE
        else:
            state = STATE_ALIVE
        return state, age, missed, tuple(notes)

    def status(self, device: str, *, now: int) -> DeviceStatus:
        """某设备在 ``now`` 时刻的状态；从未收到过心跳 → ``UNKNOWN``。"""
        name = _require_device(device)
        moment = _require_now(now)
        with self._lock:
            record = self._records.get(name)
            state, age, missed, notes = self._state_for(record, moment)
        return DeviceStatus(
            device=name, state=state,
            seq=None if record is None else int(record.seq),
            seen_at=None if record is None else int(record.seen_at),
            age_ms=age, missed=missed, notes=notes)

    def observe(self, heartbeat: Any, *, now: int) -> Observation:
        """收一条心跳并返回判定结果。

        采纳规则：同一设备的 ``seq`` 必须**严格递增**。``seq`` 未递增时丢弃
        该心跳（保留原记录），``accepted`` 为 ``False``，``notes`` 带
        ``duplicate_or_reordered``；状态仍按原记录判定——所以一个迟到的旧包
        既不会把 ``last_seen`` 改旧，也不会把已经 ``STALE`` 的设备刷成 ``ALIVE``。
        """
        beat = _as_heartbeat(heartbeat)
        moment = _require_now(now)
        with self._lock:
            previous = self._records.get(beat.device)
            pre_notes = []
            if moment < beat.seen_at:
                pre_notes.append(NOTE_CLOCK_SKEW)
            accepted = previous is None or beat.seq > previous.seq
            if accepted:
                record = _Record(seen_at=int(beat.seen_at), seq=int(beat.seq))
                self._records[beat.device] = record
                self._registered.add(beat.device)
            else:
                record = previous
                pre_notes.append(NOTE_DUPLICATE_OR_REORDERED)
            state, age, missed, state_notes = self._state_for(record, moment)
        return Observation(
            device=beat.device, accepted=accepted, state=state,
            seq=None if record is None else int(record.seq),
            seen_at=None if record is None else int(record.seen_at),
            age_ms=age, missed=missed,
            notes=_merge_notes(pre_notes, state_notes))

    def snapshot(self, *, now: int) -> Tuple[DeviceStatus, ...]:
        """全部已知设备在 ``now`` 时刻的状态，按 ``device`` 字典序。

        这是界面 / 派发侧唯一需要消费的汇总入口：每条都带 ``state`` 与
        ``age_ms``；``UNKNOWN`` 设备的 ``age_ms`` 恒为 ``None``。
        """
        moment = _require_now(now)
        with self._lock:
            known = sorted(set(self._registered) | set(self._records))
            rows = []
            for name in known:
                record = self._records.get(name)
                state, age, missed, notes = self._state_for(record, moment)
                rows.append(DeviceStatus(
                    device=name, state=state,
                    seq=None if record is None else int(record.seq),
                    seen_at=None if record is None else int(record.seen_at),
                    age_ms=age, missed=missed, notes=notes))
        return tuple(rows)


# TODO(接入): 由派发 / 监控侧在转派前调用
#   tracker.snapshot(now=caller_now_ms)，只把 ALIVE / STALE 视为可派发；
#   UNKNOWN 先去排查心跳通道，DEAD 才摘除并重排任务。
#   本模块不新增运行入口、不调用 run_agent、不自行读时钟或发网络流量。
