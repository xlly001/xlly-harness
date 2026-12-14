# -*- coding: utf-8 -*-
"""跨会话记忆的存取：作用域、三态、有效期、写入模式、来源与容量（2026-11-10）。

定位
----
本模块只回答四个问题：**记什么、记多久、谁能读、从哪来**。它不落盘、不读
时钟、不联网、不判断操作系统（四端同一份代码）。所有时间读数由调用方传入，
这样「过期」不是某次 ``time.time()`` 的偶然结果，而是调用方可以复算的事实。

作用域三层、身份分区与「不许静默取第一个」
------------------------------------------
作用域固定三层（第三层 ``SCOPE_USER`` 即全局层）：:

    SCOPE_SESSION  → SCOPE_PROJECT → SCOPE_USER (global)

记录键是 ``(scope, owner, key)``：session 层的 ``owner`` 取 ``session_id``，
project 层取 ``project_id``，global 层恒为 ``""``。不带身份时两层都落在
``""`` 共享命名空间（兼容旧用法）；用 :meth:`MemoryStore.view` 给同一个后端
加身份后，隔离是**键级**的：

* 同 session 写 → 同 session 读：命中；另一 session：未命中（不是「读到了
  再标不可见」，而是根本没有匹配到同一个键）；
* project 写 → 同 project 的另一 session：命中；另一 project：未命中；
* global 写 → 任意视图：命中。

``get`` 的可见性按「会话 → 项目 → 用户」叠加，但**返回值不是单个值**，而是
:class:`Lookup`：每层一个 :class:`LayerResult`，各自带 ``present`` 与
``value``。同名 key 在三层并存时，三层都会出现在结果里，调用方自己决定用
哪一层。:class:`Lookup` 提供 ``count`` 与 :meth:`Lookup.exactly_one`：

* ``count == 0`` → ``exactly_one()`` 抛 :class:`NoCandidateError`；
* ``count == 1`` → 返回唯一那一层（带 ``scope`` / ``value`` / ``source``）；
* ``count > 1`` → 抛 :class:`AmbiguousLookupError`，带 ``scopes`` 与
  ``count``，调用方必须用 ``at(scope)`` / ``present_scopes()`` 显式选择。

本模块刻意**不提供** ``lookup.value`` 与 ``lookup.first()``——两者都是
「静默取第一个」的另一种写法，会把「项目层也有值」这个事实藏起来。

``None`` / 空串 / 缺失三态
--------------------------
``get`` 的每层结果有三种状态：

* :data:`STATUS_FOUND`：命中，``value`` 可能是 ``None``、``""``、``0``；
* :data:`STATUS_EXPIRED`：这条记过但已过期，``value`` 不交付，但保留
  ``source`` / ``written_at`` / ``expires_at`` / ``write_count`` 供追溯；
* :data:`STATUS_MISSING`：从来没记过。

区分「显式记了 ``None``」与「没记过」靠独立哨兵 :data:`MISSING`，判断只用
:func:`is_missing`。``None`` 永远不当哨兵。``MISSING`` 是模块级单例：
``copy`` / ``deepcopy`` / ``pickle`` 都还原成同一身份，``put`` 也拒绝把哨兵
本身当值写入。本模块没有落盘或 JSON 序列化路径；用户存 ``None`` / ``""``
后即使经一次 JSON 往返，读出来仍是原值，不会被 ``is_missing`` 误判。

有效期
------
条目带 ``expires_at``：``None`` 表示永不过期，``0`` 表示到期时刻为 0（在
``now >= 0`` 时立即过期）。判定规则是 ``now >= expires_at`` 即过期，**到期
时刻本身算过期**。过期条目仍留在存储里（所以 ``get`` 能报 ``expired``），
容量按「存量记录」计数；要回收请显式调用 :meth:`MemoryStore.purge_expired`，
本模块不做任何静默淘汰。

写入模式
--------
``put`` 的 ``mode`` 是**必填关键字参数**，没有默认值：漏传由 Python 直接抛
``TypeError``；传 ``None`` 或未登记值抛 ``invalid_mode``。三种模式：

* :data:`MODE_REPLACE`：覆盖（不存在则新建）；
* :data:`MODE_KEEP_EXISTING`：已有**未过期**条目则保留原值，返回
  ``written=False``；已有条目已过期则视为「忘了」，允许写入；
* :data:`MODE_FAIL_IF_EXISTS`：已有未过期条目则抛 :class:`KeyExistsError`；
  已过期条目不算「已存在」，允许写入。

每次真正落下去都会把 ``write_count`` 加一（覆盖与过期替换都算），
``KEEP_EXISTING`` 保留旧值与旧计数，``FAIL_IF_EXISTS`` 不写入也不加计数。
因此 :class:`LayerResult` 与 :class:`Hit` 都能回答「这个 key 被写过几次」，
不必做完整历史也能看出「上次是怎么想的」。计量维度统一为
``(scope, owner, key)`` 这条记录本身：同一 key 在 session 与 project 各写
各算，两个读数**不可相加**（相加得到既非层内、也非全局的怪数）。

来源可溯
--------
每次写入都必须带非空 ``source``（写入方标识）。``source=""``、纯空白、非字符
串都报 ``invalid_source``。``search`` 的每条命中都带 ``scope`` / ``key`` /
``value`` / ``source`` / ``written_at`` / ``write_count``，不存在无来源的命中。

容量与淘汰
----------
``max_entries=None`` 不限；``0`` 表示「一条都不许写」；正整数是存量上限。
超过上限抛 :class:`StoreFull`，带本视图条数、后端条数与上限。本模块**不做 LRU**：
被淘汰的记忆对用户是「它忘了」，必须让人看见，而不是悄悄少一条。容量按
**共享后端的存量记录**计数，``view`` 之间共享同一个上限，避免同一后端在不
同视图里各算一套容量。

与容量相反，``len()`` / :meth:`MemoryStore.stats` /
:meth:`MemoryStore.purge_expired` 是**视图级**的：只覆盖本视图可见的
``(scope, owner)`` 桶（global 层对一切视图可见），不把别的 session /
project 存了多少条交出去。容量判定仍是共享物理约束，但读数分两个名字：
``StoreFull.count`` 与 ``len()`` 同口径（本视图条数），
``StoreFull.backend_count`` 才是后端存量，二者不可互换。

国际化
------
所有面向用户的错误文案登记在 ``_MESSAGES``，10 个预设语种齐全，占位符跨
语种一致。取词辅助函数 :func:`_text` 的第一个形参叫 ``message_key``，不叫
``key``——避免与本模块到处出现的业务键 ``key`` 及其占位符 ``{key}`` 撞名。

线程安全：实例内一把 ``threading.RLock``；纯标准库，零第三方依赖。
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

__all__ = [
    "SCOPE_USER",
    "SCOPE_PROJECT",
    "SCOPE_SESSION",
    "SCOPES",
    "READ_ORDER",
    "MODE_REPLACE",
    "MODE_KEEP_EXISTING",
    "MODE_FAIL_IF_EXISTS",
    "MODES",
    "STATUS_FOUND",
    "STATUS_EXPIRED",
    "STATUS_MISSING",
    "STATUSES",
    "ERR_INVALID_SCOPE",
    "ERR_SCOPE_NOT_INCLUDED",
    "ERR_INVALID_KEY",
    "ERR_INVALID_VALUE",
    "ERR_INVALID_MODE",
    "ERR_INVALID_SOURCE",
    "ERR_INVALID_NOW",
    "ERR_INVALID_EXPIRES",
    "ERR_INVALID_CAPACITY",
    "ERR_INVALID_IDENTITY",
    "ERR_STORE_FULL",
    "ERR_KEY_EXISTS",
    "ERR_NO_CANDIDATE",
    "ERR_AMBIGUOUS",
    "LANGS",
    "I18N_PREFIX",
    "MESSAGE_KEYS",
    "MISSING",
    "is_missing",
    "MemoryStoreError",
    "StoreFull",
    "KeyExistsError",
    "NoCandidateError",
    "AmbiguousLookupError",
    "Entry",
    "LayerResult",
    "Lookup",
    "PutResult",
    "Hit",
    "MemoryStore",
    "i18n_keys",
    "missing_translations",
]

# ── 作用域 ─────────────────────────────────────────────────────
SCOPE_USER = "user"
SCOPE_PROJECT = "project"
SCOPE_SESSION = "session"

#: 全部合法作用域（无优先级含义，仅用于校验）。
SCOPES: Tuple[str, ...] = (SCOPE_USER, SCOPE_PROJECT, SCOPE_SESSION)

#: 读取时的可见性叠加顺序：先看会话，再看项目，最后看用户。
READ_ORDER: Tuple[str, ...] = (SCOPE_SESSION, SCOPE_PROJECT, SCOPE_USER)

# ── 写入模式 ───────────────────────────────────────────────────
MODE_REPLACE = "replace"
MODE_KEEP_EXISTING = "keep_existing"
MODE_FAIL_IF_EXISTS = "fail_if_exists"

MODES: Tuple[str, ...] = (MODE_REPLACE, MODE_KEEP_EXISTING, MODE_FAIL_IF_EXISTS)

# ── 读取状态 ───────────────────────────────────────────────────
STATUS_FOUND = "found"
STATUS_EXPIRED = "expired"
STATUS_MISSING = "missing"

STATUSES: Tuple[str, ...] = (STATUS_FOUND, STATUS_EXPIRED, STATUS_MISSING)

# ── 错误码：稳定字符串，调用方会按它分支，不许随手改名 ─────────
ERR_INVALID_SCOPE = "invalid_scope"
ERR_SCOPE_NOT_INCLUDED = "scope_not_included"
ERR_INVALID_KEY = "invalid_key"
ERR_INVALID_VALUE = "invalid_value"
ERR_INVALID_MODE = "invalid_mode"
ERR_INVALID_SOURCE = "invalid_source"
ERR_INVALID_NOW = "invalid_now"
ERR_INVALID_EXPIRES = "invalid_expires"
ERR_INVALID_CAPACITY = "invalid_capacity"
ERR_INVALID_IDENTITY = "invalid_identity"
ERR_STORE_FULL = "store_full"
ERR_KEY_EXISTS = "key_exists"
ERR_NO_CANDIDATE = "no_candidate"
ERR_AMBIGUOUS = "ambiguous_lookup"

#: 展示层 i18n key 前缀。
I18N_PREFIX = "core.memory_store."

#: 错误码 → i18n key。
MESSAGE_KEYS: Dict[str, str] = {
    ERR_INVALID_SCOPE: I18N_PREFIX + "invalid_scope",
    ERR_SCOPE_NOT_INCLUDED: I18N_PREFIX + "scope_not_included",
    ERR_INVALID_KEY: I18N_PREFIX + "invalid_key",
    ERR_INVALID_VALUE: I18N_PREFIX + "invalid_value",
    ERR_INVALID_MODE: I18N_PREFIX + "invalid_mode",
    ERR_INVALID_SOURCE: I18N_PREFIX + "invalid_source",
    ERR_INVALID_NOW: I18N_PREFIX + "invalid_now",
    ERR_INVALID_EXPIRES: I18N_PREFIX + "invalid_expires",
    ERR_INVALID_CAPACITY: I18N_PREFIX + "invalid_capacity",
    ERR_INVALID_IDENTITY: I18N_PREFIX + "invalid_identity",
    ERR_STORE_FULL: I18N_PREFIX + "store_full",
    ERR_KEY_EXISTS: I18N_PREFIX + "key_exists",
    ERR_NO_CANDIDATE: I18N_PREFIX + "no_candidate",
    ERR_AMBIGUOUS: I18N_PREFIX + "ambiguous_lookup",
}

#: 与 ``xlly_harness/i18n.py`` 的 ``LANGS`` 同一组代号；此处不 import 它，
#: 因为取词只需要 ``current()``，词条块由本模块自带（可无损迁入全局目录）。
LANGS: Tuple[str, ...] = (
    "zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW",
)

_MESSAGES = {
    I18N_PREFIX + "invalid_scope": {
        "zh": "作用域无效：{scope}；只能是 session / project / user",
        "en": "Invalid scope: {scope}; expected session / project / user",
        "ja": "スコープが無効です：{scope}。session / project / user のいずれかです",
        "ko": "범위가 잘못되었습니다: {scope}. session / project / user 중 하나여야 합니다",
        "es": "Ámbito no válido: {scope}; debe ser session / project / user",
        "fr": "Portée invalide : {scope} ; attendu session / project / user",
        "de": "Ungültiger Bereich: {scope}; erwartet session / project / user",
        "ru": "Недопустимая область: {scope}; ожидается session / project / user",
        "pt": "Escopo inválido: {scope}; esperado session / project / user",
        "zh-TW": "作用域無效：{scope}；只能是 session / project / user",
    },
    I18N_PREFIX + "scope_not_included": {
        "zh": "本次查询未包含作用域 {scope}",
        "en": "Scope {scope} was not included in this lookup",
        "ja": "この参照にはスコープ {scope} が含まれていません",
        "ko": "이 조회에 범위 {scope}가 포함되지 않았습니다",
        "es": "El ámbito {scope} no se incluyó en esta consulta",
        "fr": "La portée {scope} n'était pas incluse dans cette consultation",
        "de": "Bereich {scope} war in dieser Abfrage nicht enthalten",
        "ru": "Область {scope} не входила в этот запрос",
        "pt": "O escopo {scope} não foi incluído nesta consulta",
        "zh-TW": "本次查詢未包含作用域 {scope}",
    },
    I18N_PREFIX + "invalid_key": {
        "zh": "记忆键无效：必须是非空字符串",
        "en": "Invalid memory key: must be a non-empty string",
        "ja": "記憶キーが無効です：空でない文字列が必要です",
        "ko": "기억 키가 잘못되었습니다: 비어 있지 않은 문자열이어야 합니다",
        "es": "Clave de memoria no válida: debe ser una cadena no vacía",
        "fr": "Clé de mémoire invalide : chaîne non vide requise",
        "de": "Ungültiger Gedächtnisschlüssel: nicht leerer Text erforderlich",
        "ru": "Недопустимый ключ памяти: нужна непустая строка",
        "pt": "Chave de memória inválida: deve ser uma string não vazia",
        "zh-TW": "記憶鍵無效：必須是非空字串",
    },
    I18N_PREFIX + "invalid_value": {
        "zh": "记忆值不能是缺失哨兵 MISSING；请改用 None 表示「显式没有」",
        "en": "A memory value cannot be the MISSING sentinel; use None for an explicit absence",
        "ja": "記憶値に欠落センチネル MISSING は使えません。明示的な「なし」は None を使います",
        "ko": "기억 값에 누락 센티널 MISSING을 쓸 수 없습니다. 명시적 없음은 None을 사용하세요",
        "es": "El valor de memoria no puede ser el centinela MISSING; use None para una ausencia explícita",
        "fr": "La valeur de mémoire ne peut pas être le sentinelle MISSING ; utilisez None pour une absence explicite",
        "de": "Ein Gedächtniswert darf nicht der MISSING-Sentinel sein; nutzen Sie None für explizite Abwesenheit",
        "ru": "Значение памяти не может быть маркером MISSING; для явного отсутствия используйте None",
        "pt": "O valor de memória não pode ser o sentinela MISSING; use None para ausência explícita",
        "zh-TW": "記憶值不能是缺失哨兵 MISSING；請改用 None 表示「顯式沒有」",
    },
    I18N_PREFIX + "invalid_mode": {
        "zh": "写入模式无效：{mode}；必须是 replace / keep_existing / fail_if_exists",
        "en": "Invalid write mode: {mode}; expected replace / keep_existing / fail_if_exists",
        "ja": "書き込みモードが無効です：{mode}。replace / keep_existing / fail_if_exists のいずれかです",
        "ko": "쓰기 모드가 잘못되었습니다: {mode}. replace / keep_existing / fail_if_exists 중 하나여야 합니다",
        "es": "Modo de escritura no válido: {mode}; debe ser replace / keep_existing / fail_if_exists",
        "fr": "Mode d'écriture invalide : {mode} ; attendu replace / keep_existing / fail_if_exists",
        "de": "Ungültiger Schreibmodus: {mode}; erwartet replace / keep_existing / fail_if_exists",
        "ru": "Недопустимый режим записи: {mode}; ожидается replace / keep_existing / fail_if_exists",
        "pt": "Modo de escrita inválido: {mode}; esperado replace / keep_existing / fail_if_exists",
        "zh-TW": "寫入模式無效：{mode}；必須是 replace / keep_existing / fail_if_exists",
    },
    I18N_PREFIX + "invalid_source": {
        "zh": "来源标识无效：必须是非空字符串（写入方标识）",
        "en": "Invalid source: must be a non-empty string identifying the writer",
        "ja": "出所識別子が無効です：書き込み元を示す空でない文字列が必要です",
        "ko": "출처 식별자가 잘못되었습니다: 작성자를 나타내는 비어 있지 않은 문자열이어야 합니다",
        "es": "Origen no válido: debe ser una cadena no vacía que identifique al escritor",
        "fr": "Source invalide : chaîne non vide identifiant l'auteur de l'écriture requise",
        "de": "Ungültige Quelle: nicht leerer Text zur Kennzeichnung des Schreibers erforderlich",
        "ru": "Недопустимый источник: нужна непустая строка, идентифицирующая писавшего",
        "pt": "Origem inválida: deve ser uma string não vazia que identifique quem escreveu",
        "zh-TW": "來源標識無效：必須是非空字串（寫入方標識）",
    },
    I18N_PREFIX + "invalid_now": {
        "zh": "时间读数无效：now 必须是有限数值（由调用方传入，本模块不读时钟）",
        "en": "Invalid time reading: now must be a finite number supplied by the caller; this module never reads the clock",
        "ja": "時刻が無効です：now は呼び出し側が渡す有限の数値である必要があります（本モジュールは時計を読みません）",
        "ko": "시간 값이 잘못되었습니다: now는 호출자가 전달한 유한한 숫자여야 합니다(이 모듈은 시계를 읽지 않습니다)",
        "es": "Lectura de tiempo no válida: now debe ser un número finito aportado por el llamador; este módulo nunca lee el reloj",
        "fr": "Lecture de temps invalide : now doit être un nombre fini fourni par l'appelant ; ce module ne lit jamais l'horloge",
        "de": "Ungültige Zeitangabe: now muss eine vom Aufrufer gelieferte endliche Zahl sein; dieses Modul liest nie die Uhr",
        "ru": "Недопустимое значение времени: now должно быть конечным числом от вызывающего кода; модуль не читает часы",
        "pt": "Leitura de tempo inválida: now deve ser um número finito fornecido pelo chamador; este módulo nunca lê o relógio",
        "zh-TW": "時間讀數無效：now 必須是有限數值（由呼叫方傳入，本模組不讀時鐘）",
    },
    I18N_PREFIX + "invalid_expires": {
        "zh": "过期时间无效：expires_at 必须是 None（永不过期）或有限数值",
        "en": "Invalid expiry: expires_at must be None (never expires) or a finite number",
        "ja": "有効期限が無効です：expires_at は None（無期限）または有限の数値です",
        "ko": "만료 시간이 잘못되었습니다: expires_at은 None(만료 없음) 또는 유한한 숫자여야 합니다",
        "es": "Caducidad no válida: expires_at debe ser None (nunca caduca) o un número finito",
        "fr": "Expiration invalide : expires_at doit être None (jamais) ou un nombre fini",
        "de": "Ungültiger Ablaufzeitpunkt: expires_at muss None (nie) oder eine endliche Zahl sein",
        "ru": "Недопустимый срок действия: expires_at должен быть None (бессрочно) или конечным числом",
        "pt": "Expiração inválida: expires_at deve ser None (nunca expira) ou um número finito",
        "zh-TW": "過期時間無效：expires_at 必須是 None（永不過期）或有限數值",
    },
    I18N_PREFIX + "invalid_capacity": {
        "zh": "容量上限无效：{capacity}；max_entries 必须是 None（不限）或非负整数",
        "en": "Invalid capacity: {capacity}; max_entries must be None (unlimited) or a non-negative integer",
        "ja": "容量上限が無効です：{capacity}。max_entries は None（無制限）または非負整数です",
        "ko": "용량 상한이 잘못되었습니다: {capacity}. max_entries는 None(무제한) 또는 음이 아닌 정수여야 합니다",
        "es": "Límite de capacidad no válido: {capacity}; max_entries debe ser None (ilimitado) o un entero no negativo",
        "fr": "Capacité invalide : {capacity} ; max_entries doit être None (illimité) ou un entier positif ou nul",
        "de": "Ungültige Kapazität: {capacity}; max_entries muss None (unbegrenzt) oder eine nicht negative Ganzzahl sein",
        "ru": "Недопустимая ёмкость: {capacity}; max_entries должен быть None (без ограничения) или неотрицательным целым",
        "pt": "Capacidade inválida: {capacity}; max_entries deve ser None (ilimitado) ou um inteiro não negativo",
        "zh-TW": "容量上限無效：{capacity}；max_entries 必須是 None（不限）或非負整數",
    },
    I18N_PREFIX + "store_full": {
        "zh": "记忆已满：本视图 {count} 条，后端共 {backend_count} 条，上限 {max_entries} 条；本次未写入，也不会自动淘汰旧记忆",
        "en": "Memory is full: {count} entries visible to this view, {backend_count} in the backend, limit {max_entries}; nothing was written and no old memory was silently evicted",
        "ja": "記憶が満杯です：このビューでは {count} 件、バックエンド全体で {backend_count} 件、上限 {max_entries} 件。今回は書き込まず、古い記憶も自動削除しません",
        "ko": "기억이 가득 찼습니다: 이 뷰에서 {count}개, 백엔드 전체 {backend_count}개, 상한 {max_entries}개. 이번에는 쓰지 않았고 오래된 기억도 자동 삭제하지 않았습니다",
        "es": "La memoria está llena: {count} entradas visibles para esta vista, {backend_count} en el backend, límite {max_entries}; no se escribió nada ni se expulsó memoria antigua en silencio",
        "fr": "Mémoire pleine : {count} entrées visibles pour cette vue, {backend_count} dans le backend, limite {max_entries} ; rien n'a été écrit et aucune ancienne mémoire n'a été évincée en silence",
        "de": "Gedächtnis voll: {count} für diese Ansicht sichtbare Einträge, {backend_count} im Backend, Obergrenze {max_entries}; nichts wurde geschrieben, altes Gedächtnis nicht still verdrängt",
        "ru": "Память заполнена: {count} записей видно этому представлению, {backend_count} в бэкенде, предел {max_entries}; ничего не записано, старые записи молча не вытеснялись",
        "pt": "Memória cheia: {count} entradas visíveis para esta visualização, {backend_count} no backend, limite {max_entries}; nada foi escrito e nenhuma memória antiga foi removida em silêncio",
        "zh-TW": "記憶已滿：本視圖 {count} 條，後端共 {backend_count} 條，上限 {max_entries} 條；本次未寫入，也不會自動淘汰舊記憶",
    },
    I18N_PREFIX + "key_exists": {
        "zh": "作用域 {scope} 中已存在键 {key}，本次未覆盖",
        "en": "Key {key} already exists in scope {scope}; existing value was not overwritten",
        "ja": "スコープ {scope} にキー {key} が既に存在します。今回は上書きしません",
        "ko": "범위 {scope}에 키 {key}가 이미 있습니다. 이번에는 덮어쓰지 않았습니다",
        "es": "La clave {key} ya existe en el ámbito {scope}; no se sobrescribió",
        "fr": "La clé {key} existe déjà dans la portée {scope} ; pas d'écrasement",
        "de": "Schlüssel {key} existiert bereits im Bereich {scope}; kein Überschreiben",
        "ru": "Ключ {key} уже существует в области {scope}; перезапись не выполнялась",
        "pt": "A chave {key} já existe no escopo {scope}; não foi sobrescrita",
        "zh-TW": "作用域 {scope} 中已存在鍵 {key}，本次未覆蓋",
    },
    I18N_PREFIX + "invalid_identity": {
        "zh": "身份标识无效：{identity}；session_id / project_id 必须是 None 或非空字符串",
        "en": "Invalid identity: {identity}; session_id / project_id must be None or a non-empty string",
        "ja": "身分識別子が無効です：{identity}。session_id / project_id は None または空でない文字列です",
        "ko": "신원 식별자가 잘못되었습니다: {identity}. session_id / project_id는 None 또는 비어 있지 않은 문자열이어야 합니다",
        "es": "Identidad no válida: {identity}; session_id / project_id deben ser None o una cadena no vacía",
        "fr": "Identité invalide : {identity} ; session_id / project_id doivent être None ou une chaîne non vide",
        "de": "Ungültige Identität: {identity}; session_id / project_id müssen None oder ein nicht leerer Text sein",
        "ru": "Недопустимая идентичность: {identity}; session_id / project_id должны быть None или непустой строкой",
        "pt": "Identidade inválida: {identity}; session_id / project_id devem ser None ou uma string não vazia",
        "zh-TW": "身分標識無效：{identity}；session_id / project_id 必須是 None 或非空字串",
    },
    I18N_PREFIX + "no_candidate": {
        "zh": "键 {key} 在本次可见范围内没有任何候选（全部缺失或过期）",
        "en": "Key {key} has no candidate in the visible scopes (all missing or expired)",
        "ja": "キー {key} には今回の可視範囲に候補がありません（すべて欠落または期限切れ）",
        "ko": "키 {key}에 이번 가시 범위의 후보가 없습니다(모두 누락 또는 만료)",
        "es": "La clave {key} no tiene candidato en los ámbitos visibles (todos ausentes o caducados)",
        "fr": "La clé {key} n'a aucun candidat dans les portées visibles (tous absents ou expirés)",
        "de": "Schlüssel {key} hat keinen Kandidaten in den sichtbaren Bereichen (alle fehlen oder sind abgelaufen)",
        "ru": "У ключа {key} нет кандидатов в видимых областях (все отсутствуют или истекли)",
        "pt": "A chave {key} não tem candidato nos escopos visíveis (todos ausentes ou expirados)",
        "zh-TW": "鍵 {key} 在本次可見範圍內沒有任何候選（全部缺失或過期）",
    },
    I18N_PREFIX + "ambiguous_lookup": {
        "zh": "键 {key} 有 {count} 个候选，不能静默取第一个；请用 at(scope) 或 present_scopes() 明确选择",
        "en": "Key {key} has {count} candidates; the first one must not be picked silently—use at(scope) or present_scopes()",
        "ja": "キー {key} に {count} 件の候補があります。先頭を暗黙に選ばず、at(scope) か present_scopes() で明示してください",
        "ko": "키 {key}에 후보가 {count}개 있습니다. 첫 번째를 암묵적으로 고르지 말고 at(scope) 또는 present_scopes()로 명시하세요",
        "es": "La clave {key} tiene {count} candidatos; no se debe elegir el primero en silencio: use at(scope) o present_scopes()",
        "fr": "La clé {key} a {count} candidats ; ne prenez pas le premier en silence : utilisez at(scope) ou present_scopes()",
        "de": "Schlüssel {key} hat {count} Kandidaten; der erste darf nicht still gewählt werden—nutzen Sie at(scope) oder present_scopes()",
        "ru": "У ключа {key} {count} кандидатов; нельзя молча брать первый — используйте at(scope) или present_scopes()",
        "pt": "A chave {key} tem {count} candidatos; não escolha o primeiro em silêncio: use at(scope) ou present_scopes()",
        "zh-TW": "鍵 {key} 有 {count} 個候選，不能靜默取第一個；請用 at(scope) 或 present_scopes() 明確選擇",
    },
}


# ── 缺失哨兵：与 None / "" / 0 严格区分 ─────────────────────────
class _MissingType:
    """``MISSING`` 的类型。不要实例化，直接用模块级 ``MISSING``。

    哨兵用**身份**判定，所以任何「复制/序列化之后变成另一个对象」的路径都
    必须被堵死：``copy`` / ``deepcopy`` 返回自身，``pickle`` 还原回同一个
    模块级单例。否则同进程内一次 ``copy`` 就会让 ``is_missing`` 失灵。
    """

    __slots__ = ()

    _instance = None

    def __new__(cls) -> "_MissingType":
        # 任何构造路径都回到同一个单例：连 ``type(MISSING)()`` 也不能造出
        # 一个「看起来像缺失、身份却不是它」的对象。
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "MISSING"

    def __copy__(self) -> "_MissingType":
        return self

    def __deepcopy__(self, memo: Any) -> "_MissingType":
        return self

    def __reduce__(self) -> Tuple[Any, Tuple[()]]:
        return (_restore_missing, ())


MISSING = _MissingType()


def _restore_missing() -> _MissingType:
    """``pickle`` 反序列化入口：永远还原成同一个模块级哨兵。"""
    return MISSING


def is_missing(value: Any) -> bool:
    """判断是否为缺失哨兵；``None`` / ``""`` / ``0`` 都返回 False。"""
    return value is MISSING


# ── i18n ────────────────────────────────────────────────────────
DEFAULT_LANG = "zh"


def _text(message_key: str, **params: Any) -> str:
    """按当前语种取词；缺语种回落 ``zh``，再缺回落 key。

    第一个形参刻意叫 ``message_key``，不叫 ``key``：本模块到处是业务键
    ``key``，词条里也有 ``{key}`` 占位符，形参撞名会导致
    ``got multiple values for argument 'key'``。
    """
    item = _MESSAGES.get(message_key) or {}
    lang = DEFAULT_LANG
    try:
        from ..i18n import current as _current

        lang = _current() or DEFAULT_LANG
    except Exception:                                       # noqa: BLE001
        lang = DEFAULT_LANG
    text = item.get(lang) or item.get("zh") or message_key
    if params:
        try:
            return text.format(**params)
        except (KeyError, IndexError, ValueError):
            return text
    return text


def i18n_keys() -> Tuple[str, ...]:
    """本模块使用的全部 i18n key（供词条迁移脚本核对）。"""
    return tuple(sorted(_MESSAGES))


def missing_translations() -> Dict[str, Tuple[str, ...]]:
    """返回 ``{key: (缺失语种, ...)}``；空 dict 表示 10 个预设语种齐全。"""
    out: Dict[str, Tuple[str, ...]] = {}
    for message_key, item in _MESSAGES.items():
        miss = tuple(lang for lang in LANGS
                     if not str(item.get(lang) or "").strip())
        if miss:
            out[message_key] = miss
    return out


# ── 异常 ────────────────────────────────────────────────────────
class MemoryStoreError(Exception):
    """记忆存取的结构化错误基类。

    ``code`` 是稳定字符串（``ERR_*`` 之一）；``params`` 是词条占位符参数。
    调用方应按 ``code`` 分支，不要解析异常文本。
    """

    def __init__(self, code: str, params: Optional[Dict[str, Any]] = None):
        self.code = code
        self.params: Dict[str, Any] = dict(params or {})
        self.message_key = MESSAGE_KEYS.get(code, "")
        super().__init__(code)

    def __str__(self) -> str:
        if not self.params:
            return self.code
        pairs = ", ".join("%s=%r" % (name, self.params[name])
                          for name in sorted(self.params))
        return "%s (%s)" % (self.code, pairs)


class StoreFull(MemoryStoreError):
    """容量已满；带本视图条数、后端条数与上限，绝不静默淘汰。

    ``count`` 是**触发本次写入的视图**看得见的存量条数，与 ``len(view)``
    同口径；``backend_count`` 是**共享后端**的存量条数，也就是容量判定
    实际比较的那个数；``max_entries`` 是共享上限。三者**不可互换**。

    ``count < backend_count`` 是正常现象：别的视图也在占共享容量，差额
    就是它们的可见条目（以及它们各自看到的 global 层）。单租户——只有这
    一个视图在写、后端没有别的记录——时两者相等，这不是少算，而是没有
    差额可算。容量判定永远用 ``backend_count``，不是 ``count``。
    """

    def __init__(self, count: int, backend_count: int, max_entries: int):
        self.count = int(count)
        self.backend_count = int(backend_count)
        self.max_entries = int(max_entries)
        super().__init__(ERR_STORE_FULL, {
            "count": self.count,
            "backend_count": self.backend_count,
            "max_entries": self.max_entries,
        })


class KeyExistsError(MemoryStoreError):
    """``fail_if_exists`` 撞上未过期条目；``existing`` 是原有条目。"""

    def __init__(self, scope: str, key: str, existing: "Entry"):
        self.scope = scope
        self.key = key
        self.existing = existing
        super().__init__(ERR_KEY_EXISTS, {"scope": scope, "key": key})


class NoCandidateError(MemoryStoreError):
    """``exactly_one()`` 在 0 个候选时抛出；``count`` 恒为 0。"""

    def __init__(self, key: str):
        self.key = key
        self.count = 0
        super().__init__(ERR_NO_CANDIDATE, {"key": key})


class AmbiguousLookupError(MemoryStoreError):
    """``exactly_one()`` 在多于 1 个候选时抛出；带候选层名与数量。"""

    def __init__(self, key: str, scopes: Tuple[str, ...]):
        self.key = key
        self.scopes: Tuple[str, ...] = tuple(scopes)
        self.count = len(self.scopes)
        super().__init__(ERR_AMBIGUOUS, {"key": key, "count": self.count})


# ── 数据类 ──────────────────────────────────────────────────────
@dataclass(frozen=True)
class Entry:
    """一条记忆的不可变快照（本模块不原地修改条目）。"""

    scope: str
    key: str
    value: Any
    source: str
    written_at: float
    expires_at: Optional[float]
    write_count: int = 1

    def expired(self, now: float) -> bool:
        """``now >= expires_at`` 即过期；``expires_at is None`` 永不过期。"""
        return self.expires_at is not None and now >= self.expires_at


@dataclass(frozen=True)
class LayerResult:
    """某一层对某个 key 的表态。

    ``present`` 只在 ``status == "found"`` 时为真。过期层保留来源与时间，
    但 ``value`` 置为 :data:`MISSING`：过期值不交付，只交付「它过期过」这条线索。
    ``write_count`` 的维度是 ``(scope, owner, key)`` 这条记录本身：同一 key
    在不同层各自计数，跨层相加没有意义。
    """

    scope: str
    status: str
    value: Any = MISSING
    source: str = ""
    written_at: Any = MISSING
    expires_at: Any = MISSING
    write_count: Any = MISSING

    @property
    def present(self) -> bool:
        return self.status == STATUS_FOUND

    @property
    def expired(self) -> bool:
        return self.status == STATUS_EXPIRED


@dataclass(frozen=True)
class Lookup:
    """分层读取结果。

    刻意不提供 ``value`` 便利属性，也不提供 ``first()``：两者都会把
    「有多个候选」这件事吞掉。调用方要么先看 :attr:`count`，要么在确定只有
    一个候选时用 :meth:`exactly_one`；有多个候选时必须通过 :meth:`at` /
    :attr:`layers` / :meth:`present_scopes` 显式选择。
    """

    key: str
    layers: Tuple[LayerResult, ...]

    @property
    def count(self) -> int:
        """本次可见范围内实际命中的层数（0 / 1 / 3 一目了然）。"""
        return sum(1 for layer in self.layers if layer.present)

    def at(self, scope: str) -> LayerResult:
        """取某一层的结果；未包含在本次查询里则报 ``scope_not_included``。"""
        target = _check_scope(scope)
        for layer in self.layers:
            if layer.scope == target:
                return layer
        raise MemoryStoreError(ERR_SCOPE_NOT_INCLUDED, {"scope": target})

    def present_scopes(self) -> Tuple[str, ...]:
        """本次查询中实实在在命中的层（按可见性顺序）。"""
        return tuple(layer.scope for layer in self.layers if layer.present)

    def has_any(self) -> bool:
        """是否至少有一层命中（过期与缺失都不算）。"""
        return self.count > 0

    def exactly_one(self) -> LayerResult:
        """只有一个候选时返回该层；否则显式失败，绝不静默挑选。

        * ``count == 0`` → :class:`NoCandidateError`（``code="no_candidate"``）；
        * ``count > 1`` → :class:`AmbiguousLookupError`
          （``code="ambiguous_lookup"``，带 ``count`` 与 ``scopes``）。
        """
        present = tuple(layer for layer in self.layers if layer.present)
        if not present:
            raise NoCandidateError(self.key)
        if len(present) > 1:
            raise AmbiguousLookupError(
                self.key, tuple(layer.scope for layer in present))
        return present[0]


@dataclass(frozen=True)
class PutResult:
    """一次写入的结果；``previous`` 是写入前的层状态。"""

    scope: str
    key: str
    mode: str
    written: bool
    previous: str
    entry: Entry


@dataclass(frozen=True)
class Hit:
    """检索命中；``source`` 永不可能是空串。

    ``write_count`` 与 :class:`LayerResult` 同义：都是该
    ``(scope, owner, key)`` 记录的累计写入次数，不是三层合计。
    """

    scope: str
    key: str
    value: Any
    source: str
    written_at: float
    expires_at: Optional[float]
    write_count: int


# ── 参数校验 ────────────────────────────────────────────────────
def _check_scope(scope: Any) -> str:
    if not isinstance(scope, str) or scope not in SCOPES:
        raise MemoryStoreError(ERR_INVALID_SCOPE, {"scope": scope})
    return scope


def _check_key(key: Any) -> str:
    if not isinstance(key, str) or not key.strip():
        raise MemoryStoreError(ERR_INVALID_KEY)
    return key


def _check_source(source: Any) -> str:
    if not isinstance(source, str) or not source.strip():
        raise MemoryStoreError(ERR_INVALID_SOURCE)
    return source.strip()


def _check_identity(identity: Any) -> Optional[str]:
    """``session_id`` / ``project_id``：``None`` 或非空字符串；去首尾空白。"""
    if identity is None:
        return None
    if not isinstance(identity, str) or not identity.strip():
        raise MemoryStoreError(ERR_INVALID_IDENTITY,
                               {"identity": identity})
    return identity.strip()


def _check_mode(mode: Any) -> str:
    if not isinstance(mode, str) or mode not in MODES:
        raise MemoryStoreError(ERR_INVALID_MODE, {"mode": mode})
    return mode


def _finite_number(value: Any, code: str, param: str = "") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MemoryStoreError(code, {param: value} if param else None)
    number = float(value)
    if not math.isfinite(number):
        raise MemoryStoreError(code, {param: value} if param else None)
    return number


def _check_now(now: Any) -> float:
    return _finite_number(now, ERR_INVALID_NOW)


def _check_expires(expires_at: Any) -> Optional[float]:
    if expires_at is None:
        return None
    return _finite_number(expires_at, ERR_INVALID_EXPIRES)


def _check_capacity(max_entries: Any) -> Optional[int]:
    if max_entries is None:
        return None
    if isinstance(max_entries, bool) or not isinstance(max_entries, int):
        raise MemoryStoreError(ERR_INVALID_CAPACITY,
                               {"capacity": max_entries})
    if max_entries < 0:
        raise MemoryStoreError(ERR_INVALID_CAPACITY,
                               {"capacity": max_entries})
    return max_entries


def _read_order(scopes: Any) -> Tuple[str, ...]:
    """把调用方给的 scopes 归一成稳定的可见性顺序。

    ``None`` → :data:`READ_ORDER`；单个字符串 → 该层；可迭代对象去重后按
    :data:`READ_ORDER` 排序，保证同样的输入总得到同样的层顺序。
    """
    if scopes is None:
        return READ_ORDER
    if isinstance(scopes, str):
        return (_check_scope(scopes),)
    try:
        raw = tuple(scopes)
    except TypeError:
        raise MemoryStoreError(ERR_INVALID_SCOPE, {"scope": scopes})
    picked = []
    for item in raw:
        scope = _check_scope(item)
        if scope not in picked:
            picked.append(scope)
    picked.sort(key=READ_ORDER.index)
    return tuple(picked)


# ── 存储 ────────────────────────────────────────────────────────
class MemoryStore:
    """跨会话记忆存储（内存态、线程安全、纯标准库）。

    参数
    ----
    max_entries : ``None`` 不限；``0`` 表示一条都不许写；正整数是存量上限。
                  过期条目仍占存量（这样 ``get`` 才能报 ``expired``），需要
                  回收时显式调用 :meth:`purge_expired`。
    session_id :  ``None`` 或非空字符串。为空时 session 层落在共享命名空间
                  ``""``；给出时 session 层按该 id 真分区。
    project_id :  ``None`` 或非空字符串。为空时 project 层落在共享命名空间
                  ``""``；给出时 project 层按该 id 真分区，同项目的不同
                  session 互相可见，不同项目互相不可见。
    _shared :     内部参数，由 :meth:`view` 传入，用于共享同一份记录与锁。

    隔离模型
    --------
    记录键是 ``(scope, owner, key)``：``owner`` 对 session 层取 ``session_id``，
    对 project 层取 ``project_id``，对 user/global 层恒为 ``""``。因此
    「另一 session 读不到」不是「读到了再标不可见」，而是根本没有匹配到
    同一个键；:meth:`view` 只是换一个 ``owner`` 视图，不复制数据。

    注意：容量是**共享后端**级别的（``view`` 共享同一份存量计数），这是一条
    刻意选择，避免同一个后端在不同视图里各算一套上限。
    """

    def __init__(self, max_entries: Optional[int] = None, *,
                 session_id: Optional[str] = None,
                 project_id: Optional[str] = None,
                 _shared: Optional["MemoryStore"] = None):
        if _shared is None:
            self._max_entries = _check_capacity(max_entries)
            self._lock = threading.RLock()
            self._entries: Dict[Tuple[str, str, str], Entry] = {}
        else:
            if max_entries is not None:
                raise TypeError("view 共享后端，不能再单独指定 max_entries")
            self._max_entries = _shared._max_entries
            self._lock = _shared._lock
            self._entries = _shared._entries
        self._session_id = _check_identity(session_id)
        self._project_id = _check_identity(project_id)

    # -- 只读属性 -------------------------------------------------
    @property
    def max_entries(self) -> Optional[int]:
        return self._max_entries

    @property
    def session_id(self) -> Optional[str]:
        return self._session_id

    @property
    def project_id(self) -> Optional[str]:
        return self._project_id

    def view(self, *, session_id: Optional[str] = None,
             project_id: Optional[str] = None) -> "MemoryStore":
        """创建共享同一后端、但带不同 session/project 身份的视图。

        视图之间共享记录、锁与容量；身份决定它们各自能看到哪些 session /
        project 层，``len()`` / :meth:`stats` / :meth:`purge_expired` 的
        可见范围也随之收窄。未传身份时沿用共享命名空间 ``""``。
        """
        return MemoryStore(session_id=session_id, project_id=project_id,
                           _shared=self)

    def __len__(self) -> int:
        """本视图可见的存量记录数（含已过期但尚未回收的条目）。

        可见性口径与 :meth:`get` / :meth:`search` 一致：只数
        ``owner == self._owner(scope)`` 的桶，不把别的 session / project
        存了多少条交出去。global 层对一切视图可见，因此会同时计入。
        """
        with self._lock:
            return len(self._visible_entries())

    # -- 内部辅助 -------------------------------------------------
    def _owner(self, scope: str) -> str:
        """该层在当前视图下的分区标识；user/global 层恒为共享命名空间。"""
        if scope == SCOPE_SESSION:
            return self._session_id or ""
        if scope == SCOPE_PROJECT:
            return self._project_id or ""
        return ""

    def _visible_entries(
            self) -> Tuple[Tuple[Tuple[str, str, str], Entry], ...]:
        """当前视图可见的 ``(storage_key, entry)`` 快照（调用方需持锁）。"""
        return tuple(
            (storage_key, entry)
            for storage_key, entry in self._entries.items()
            if storage_key[1] == self._owner(storage_key[0])
        )

    def _status(self, entry: Entry, now: float) -> str:
        return STATUS_EXPIRED if entry.expired(now) else STATUS_FOUND

    def _live_count(self, now: float) -> int:
        return sum(1 for _, entry in self._visible_entries()
                   if not entry.expired(now))

    # -- 写入 -----------------------------------------------------
    def put(self, scope: str, key: str, value: Any, *, mode: str,
            source: str, expires_at: Optional[float] = None,
            now: float) -> PutResult:
        """写入一条记忆。

        ``mode`` / ``source`` / ``now`` 都是必填关键字参数：漏传由 Python 抛
        ``TypeError``，传 ``None`` 或非法值由本模块抛结构化错误。返回值
        ``written=False`` 只出现在 ``keep_existing`` 保留旧值的场景。
        """
        resolved_scope = _check_scope(scope)
        resolved_key = _check_key(key)
        if is_missing(value):
            raise MemoryStoreError(ERR_INVALID_VALUE)
        resolved_mode = _check_mode(mode)
        resolved_source = _check_source(source)
        resolved_expires = _check_expires(expires_at)
        resolved_now = _check_now(now)

        with self._lock:
            owner = self._owner(resolved_scope)
            storage_key = (resolved_scope, owner, resolved_key)
            existing = self._entries.get(storage_key)
            previous = (STATUS_MISSING if existing is None
                        else self._status(existing, resolved_now))

            if resolved_mode == MODE_FAIL_IF_EXISTS and previous == STATUS_FOUND:
                raise KeyExistsError(resolved_scope, resolved_key, existing)
            if resolved_mode == MODE_KEEP_EXISTING and previous == STATUS_FOUND:
                return PutResult(
                    scope=resolved_scope, key=resolved_key,
                    mode=resolved_mode, written=False,
                    previous=previous, entry=existing,
                )

            if previous != STATUS_FOUND and self._max_entries is not None:
                # 容量按**后端存量记录**计数：过期条目仍占位，直到显式回收
                # 或被同键覆盖。同键已存在（必然已过期）时，替换不新增记录数。
                # 报错读数分账：count 用本视图条数，backend_count 用存量数。
                current = len(self._entries)
                resulting = current if existing is not None else current + 1
                if resulting > self._max_entries:
                    raise StoreFull(len(self._visible_entries()), current,
                                    self._max_entries)

            entry = Entry(
                scope=resolved_scope, key=resolved_key, value=value,
                source=resolved_source, written_at=resolved_now,
                expires_at=resolved_expires,
                write_count=(existing.write_count + 1
                             if existing is not None else 1),
            )
            self._entries[storage_key] = entry
            return PutResult(
                scope=resolved_scope, key=resolved_key, mode=resolved_mode,
                written=True, previous=previous, entry=entry,
            )

    # -- 读取 -----------------------------------------------------
    def get(self, key: str, *, now: float,
            scopes: Any = None) -> Lookup:
        """分层读取一个 key；每层各自给出 ``present`` / ``value`` / 状态。"""
        resolved_key = _check_key(key)
        resolved_now = _check_now(now)
        order = _read_order(scopes)

        layers = []
        with self._lock:
            for scope in order:
                entry = self._entries.get(
                    (scope, self._owner(scope), resolved_key))
                if entry is None:
                    layers.append(LayerResult(scope=scope,
                                              status=STATUS_MISSING))
                    continue
                status = self._status(entry, resolved_now)
                if status == STATUS_FOUND:
                    layers.append(LayerResult(
                        scope=scope, status=status, value=entry.value,
                        source=entry.source, written_at=entry.written_at,
                        expires_at=entry.expires_at,
                        write_count=entry.write_count,
                    ))
                else:
                    # 过期值不交付，但来源与时间保留，供追溯「从哪来」。
                    layers.append(LayerResult(
                        scope=scope, status=status, value=MISSING,
                        source=entry.source, written_at=entry.written_at,
                        expires_at=entry.expires_at,
                        write_count=entry.write_count,
                    ))
        return Lookup(key=resolved_key, layers=tuple(layers))

    # -- 检索 -----------------------------------------------------
    def search(self, query: str = "", *, now: float,
               scopes: Any = None) -> Tuple[Hit, ...]:
        """检索**未过期**记忆。

        空查询匹配全部；否则对 ``key`` 与字符串 ``value`` 做大小写不敏感的
        子串匹配。结果按可见性顺序、再按 key 排序。过期条目不进入结果——它们
        不是可用的记忆；要确认「记过但过期」请用 :meth:`get`。
        """
        text = "" if query is None else str(query)
        needle = text.strip().lower()
        resolved_now = _check_now(now)
        order = _read_order(scopes)

        hits = []
        with self._lock:
            for scope in order:
                owner = self._owner(scope)
                keys = sorted(key for (entry_scope, entry_owner, key)
                              in self._entries
                              if entry_scope == scope and entry_owner == owner)
                for key in keys:
                    entry = self._entries[(scope, owner, key)]
                    if entry.expired(resolved_now):
                        continue
                    value = entry.value
                    matched = (not needle
                               or needle in key.lower()
                               or (isinstance(value, str)
                                   and needle in value.lower()))
                    if not matched:
                        continue
                    hits.append(Hit(
                        scope=scope, key=key, value=value,
                        source=entry.source, written_at=entry.written_at,
                        expires_at=entry.expires_at,
                        write_count=entry.write_count,
                    ))
        return tuple(hits)

    # -- 维护 -----------------------------------------------------
    def remove(self, scope: str, key: str) -> bool:
        """删除当前视图身份下的那条记录；返回是否真的删掉了。"""
        resolved_scope = _check_scope(scope)
        resolved_key = _check_key(key)
        with self._lock:
            target = (resolved_scope, self._owner(resolved_scope),
                      resolved_key)
            return self._entries.pop(target, None) is not None

    def purge_expired(self, now: float) -> Tuple[Tuple[str, str], ...]:
        """回收**本视图可见**的已过期记录，返回 ``(scope, key)``。

        这是**显式**回收：不调用它，过期条目会继续占本视图的存量读数，容量
        满时如实报 ``store_full``，不会悄悄淘汰任何记忆。回收按
        ``(scope, owner)`` 限定，不会删掉别的 session / project 的记录；
        global 层是所有视图共享的，任一视图回收后其他视图看到 ``missing``。
        被遗弃身份的过期条目仍占用**共享容量**，需要上层按已知身份逐一回收
        或重建后端——这是共享物理上限的已知代价。
        """
        resolved_now = _check_now(now)
        removed = []
        with self._lock:
            for storage_key, entry in list(self._entries.items()):
                scope, owner, key = storage_key
                if owner != self._owner(scope):
                    continue
                if entry.expired(resolved_now):
                    del self._entries[storage_key]
                    removed.append((scope, key))
        removed.sort(key=lambda pair: (READ_ORDER.index(pair[0]), pair[1]))
        return tuple(removed)

    # -- 诊断 -----------------------------------------------------
    def stats(self, now: float) -> Dict[str, Any]:
        """本视图可见范围内的只读统计：总量、有效量、过期量、上限。

        ``total`` / ``live`` / ``expired`` 只数本视图可见的桶；``max_entries``
        是共享后端的上限（容量是物理约束，视图之间共享）。
        """
        resolved_now = _check_now(now)
        with self._lock:
            total = len(self._visible_entries())
            live = self._live_count(resolved_now)
            return {
                "total": total,
                "live": live,
                "expired": total - live,
                "max_entries": self._max_entries,
            }
