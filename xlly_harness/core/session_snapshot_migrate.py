# -*- coding: utf-8 -*-
"""会话快照逐级 schema 迁移：v1 → v2 → v3（纯函数 / 不落盘 / 不读时钟）。

[2026-11-10 新增] 任务诉求：「实现会话快照的逐级 schema 迁移（只为「跨设备续跑」
准备，不做 IO）」。本模块只回答一个问题：**一台设备交给另一台设备的旧快照，
怎么在不丢字段、不猜版本、不留半迁移对象的前提下，升到当前格式。**

为什么单独成一个模块
--------------------
``core/session_manager.restore()`` 负责本机数据根内的断点恢复，``core/types.py``
的 ``SessionSnapshot.from_dict()`` 负责「按已知字段尽力解析」。两者都不做**格式
升级**：前者假定盘上文件就是本机写的，后者读到更高版本原样保留、读到旧版本补默认
值。跨设备续跑时，旧设备写出的 v1 快照会被新设备直接按 v3 字段表读，缺失字段一律
取默认值——这会把「格式没升级」伪装成「数据本来就为空」。所以升级必须是**显式的一
步**，失败要可见、要能回滚，而不是散落在各个 ``from_dict`` 里。

版本编号与 ``core.types.CONTRACT_VERSION`` 是**两套编号**（与
``core/checkpoint_bundle.py`` 的 ``SCHEMA``/``VERSION`` 同一约定）：那边的编号管
「契约对象字段语义」，本模块的 ``SCHEMA_VERSION`` 只管「快照文件格式代数」。两套
编号各自演进，不互相冒充。

迁移链（禁止跳级）
------------------
  · ``migrate_v1_to_v2``：``history`` → ``messages``、``role`` 归一（strip+小写）、
    旧 ``extra`` 桶并入 ``_unknown``、``schema_version`` 写 2；
  · ``migrate_v2_to_v3``：逐条消息补确定性 ``seq``（已有值不覆盖、非整数直接拒）、
    补齐续跑必需且有安全默认的 ``cursor`` / ``event_seq`` / ``pending_approvals``、
    ``schema_version`` 写 3。

两级都是**独立可调用、独立可测试**的纯函数：只吃 dict、只吐 dict，不读盘、不写盘、
不读时钟（``created_at`` 由快照自身携带）、不生成随机 id。``migrate()`` 只是把两级
按 1→2→3 顺序串起来；``migrate_v2_to_v3`` 拿到 v1 会**明确拒绝**（``step_out_of_range``），
不会偷偷替调用方补跑前一级——跳级一次，回报里的「升到 v3」就不再等于「逐级校验过」。

幂等（切片重放与重试安全的前提）
--------------------------------
每一级对**已是目标版本**的快照原样深拷贝返回，输出与输入逐字段相等；``migrate()``
对 v3 输入同样原样返回。这样上层按事件切片重放、或失败重试时，重复调用第 N 次不会
把数据再改一遍，也不会因为「多跑了一次迁移」产生差异。测试对每一级都给了逐字段
相等的断言（``assertEqual`` 深比较）。

未知字段为什么进 ``_unknown`` 而不是丢弃
----------------------------------------
前向兼容的**唯一**正确做法是保留而不是静默丢弃：新设备（或未来版本的旧设备）写的
字段，本机这一版不认识，不代表它没有业务含义。丢掉未知字段等于在下游制造一次**无法
追溯的数据丢失**——快照落盘后没人能证明「这里原来有一个字段」，等到真正需要它时，
现场早已被覆盖。所以迁移把不认识的顶层键原样搬进 ``_unknown``（显式 ``_unknown``
优先于旧 ``extra``），写回时仍在同一个桶里，不冒充已知字段、也不参与语义解释。

失败即整体回滚，不留半迁移对象
------------------------------
任一级抛错，``migrate()`` 返回 ``(False, <原快照深拷贝>, <结构化 error>)``：返回值
里不会出现「v1 的字段 + v2 的字段」混在一起的半成品。实现上每一级都在自己的深拷贝
上构建全新 dict，原对象从头到尾没被改过；回滚返回的也是原快照的深拷贝，调用方后续
怎么改都不会污染输入。

JSON 原生类型是硬门（不做 ``default=str``）
-------------------------------------------
``set`` / ``bytes`` / ``tuple`` / ``datetime`` 这些类型一旦被 ``default=str`` 兜成
字符串，就再也还原不回原值：``set`` 的迭代顺序不保证、``bytes`` 会带上 ``b''`` 前缀、
``datetime`` 会丢掉 tzinfo。跨设备续跑拿到的是**看起来成功、实际已经变形**的数据，
比直接失败更糟。所以本模块在入口就做结构化拒绝（带字段路径与类型名），只接受
``dict/list/str/int/float/bool/None``，``float`` 还必须是有限值（``NaN``/``Infinity``
不是合法 JSON 数字）。对象键必须是字符串（JSON 硬要求）。

纯函数边界
----------
  · 不落盘、不读盘：持久化由调用方走 ``utils.io.save_json``；
  · 不读时钟：迁移不生成 ``created_at`` / ``updated_at``；
  · 不 import 运行入口（``run_agent`` / ``session_manager``），不持有 Session 对象；
  · 无平台分支：Windows / Linux / macOS / Termux 同一份代码。

国际化
------
唯一用户可见文本是错误与警告文案。模块内只留 i18n key + 十语种词条表
（``MESSAGES_L10N``，``lesson_index._msg`` 同款过渡写法）：key 已合并进
``xlly_harness.i18n`` 时自动走 ``t()``；未合并时按当前语种回落本地词条表，再回落
``zh``。**本批只交词条块，不改任何 i18n 文件**；文案只在错误/警告路径解析，正常
迁移路径不产生文案、不读配置。
"""
from __future__ import annotations

import copy
import math
import warnings

__all__ = [
    "SCHEMA_VERSION",
    "MIN_SCHEMA_VERSION",
    "UNKNOWN_BUCKET",
    "MESSAGES_L10N",
    "SnapshotError",
    "SnapshotTypeError",
    "SnapshotVersionError",
    "SnapshotStructureError",
    "validate_json_native",
    "detect_version",
    "migrate_v1_to_v2",
    "migrate_v2_to_v3",
    "migrate",
    "migrate_verbose",
]

#: 本模块能产出的最新格式代数（与 ``types.CONTRACT_VERSION`` 是两套编号）。
SCHEMA_VERSION = 3

#: 本模块能识别的最老格式代数；更老的一律拒绝，不猜语义。
MIN_SCHEMA_VERSION = 1

#: 未知字段的统一容器名（前向兼容桶，见模块 docstring）。
UNKNOWN_BUCKET = "_unknown"

#: 步骤标识（错误里回显，便于定位是哪一级失败）。
_LEVEL_NAMES = {1: "v1->v2", 2: "v2->v3"}

#: 落盘顺序（人眼比对用）。``schema_version`` 与 ``_unknown`` 由装配器单独安排。
_FIELD_ORDER = (
    "session_id", "state", "created_at", "updated_at", "device_id", "epoch",
    "workspace", "labels", "event_seq", "messages", "dag", "results", "context",
    "cursor", "pending_approvals", "error",
)

#: v1 认识的顶层键。不在这里的一律搬进 ``_unknown``。
_V1_KNOWN = frozenset(_FIELD_ORDER) | {
    "schema_version", "history", "extra", UNKNOWN_BUCKET,
}

#: v2/v3 认识的顶层键（``history`` / ``extra`` 已在 v1→v2 收口）。
_V2_KNOWN = frozenset(_FIELD_ORDER) | {"schema_version", UNKNOWN_BUCKET}

#: 必须是 dict 的顶层字段：结构不对直接拒，不尝试猜测。
_DICT_FIELDS = (
    "labels", "context", "cursor", "dag", "results", "pending_approvals",
)

#: v3 补齐的续跑必需字段：默认值语义为「空」，不猜内容（每级各取独立副本）。
_V3_DEFAULTS = {
    "cursor": {},
    "event_seq": 0,
    "pending_approvals": {},
}

#: 嵌套深度上限：既是防御递归/自引用结构，也是「这不是 JSON 快照」的判据。
_MAX_DEPTH = 200

_ERR_PREFIX = "session.snapshot.migrate.error."
_WARN_PREFIX = "session.snapshot.migrate.warn."


# ── 异常：带结构化字段，不靠解析 message 字符串 ──────────────
class SnapshotError(ValueError):
    """迁移器拒绝输入或迁移失败的基类。

    ``code`` / ``path`` / ``type_name`` / ``expected`` / ``level`` / ``version``
    / ``detail`` 都是结构化字段，调用方按字段分流，不必解析 ``message``。
    """

    def __init__(self, message, *, code="snapshot_error", path="", type_name="",
                 expected="", level="", version=None, detail=""):
        super().__init__(message)
        self.message = message
        self.code = code
        self.path = path
        self.type_name = type_name
        self.expected = expected
        self.level = level
        self.version = version
        self.detail = detail


class SnapshotTypeError(SnapshotError):
    """快照里出现了非 JSON 原生类型 / 非字符串键 / 顶层不是 dict。"""


class SnapshotVersionError(SnapshotError):
    """``schema_version`` 无法解析、高于本机版本、或步骤越级调用。"""


class SnapshotStructureError(SnapshotError):
    """已知字段结构不合法（如 messages 不是列表、单条消息不是 dict）。"""


# ── 文案：key × 十语种（本批只交词条块，不写 i18n 文件） ──────
MESSAGES_L10N = {
    _ERR_PREFIX + "not_a_mapping": {
        "zh": "会话快照必须是 JSON 对象（dict），实际是 {type}，已拒绝迁移。",
        "en": "A session snapshot must be a JSON object (dict), got {type}; "
              "migration refused.",
        "ja": "セッションスナップショットは JSON オブジェクト（dict）である必要が"
              "あります。実際は {type} のため移行を拒否しました。",
        "ko": "세션 스냅샷은 JSON 객체(dict)여야 합니다. 실제 값은 {type}이므로 "
              "마이그레이션을 거부했습니다.",
        "es": "La instantánea de sesión debe ser un objeto JSON (dict); se recibió "
              "{type} y se rechazó la migración.",
        "fr": "Un instantané de session doit être un objet JSON (dict), reçu {type} ; "
              "migration refusée.",
        "de": "Ein Sitzungs-Snapshot muss ein JSON-Objekt (dict) sein, erhalten: "
              "{type}; Migration abgelehnt.",
        "ru": "Снимок сессии должен быть JSON-объектом (dict), получено {type}; "
              "миграция отклонена.",
        "pt": "O instantâneo da sessão deve ser um objeto JSON (dict); recebido "
              "{type}, migração recusada.",
        "zh-TW": "工作階段快照必須是 JSON 物件（dict），實際是 {type}，已拒絕遷移。",
    },
    _ERR_PREFIX + "non_json_type": {
        "zh": "字段 {path} 的类型 {type} 不是 JSON 原生类型（只接受 "
              "dict/list/str/int/float/bool/null），迁移已拒绝，不做 default=str。",
        "en": "Field {path} has non-JSON-native type {type} (only "
              "dict/list/str/int/float/bool/null are accepted); migration refused, "
              "no default=str.",
        "ja": "フィールド {path} の型 {type} は JSON ネイティブ型ではありません"
              "（dict/list/str/int/float/bool/null のみ許可）。移行を拒否し、"
              "default=str も行いません。",
        "ko": "필드 {path}의 형식 {type}은(는) JSON 기본 형식이 아닙니다"
              "(dict/list/str/int/float/bool/null만 허용). 마이그레이션을 거부하며 "
              "default=str도 사용하지 않습니다.",
        "es": "El campo {path} tiene el tipo {type}, que no es nativo de JSON "
              "(solo dict/list/str/int/float/bool/null); migración rechazada, "
              "sin default=str.",
        "fr": "Le champ {path} a le type {type}, non natif JSON (seuls "
              "dict/list/str/int/float/bool/null sont acceptés) ; migration "
              "refusée, sans default=str.",
        "de": "Feld {path} hat den Nicht-JSON-Typ {type} (nur "
              "dict/list/str/int/float/bool/null erlaubt); Migration abgelehnt, "
              "kein default=str.",
        "ru": "Поле {path} имеет не-JSON тип {type} (допустимы только "
              "dict/list/str/int/float/bool/null); миграция отклонена, без default=str.",
        "pt": "O campo {path} tem o tipo {type}, que não é nativo de JSON (apenas "
              "dict/list/str/int/float/bool/null); migração recusada, sem default=str.",
        "zh-TW": "欄位 {path} 的型別 {type} 不是 JSON 原生型別（只接受 "
                 "dict/list/str/int/float/bool/null），遷移已拒絕，不做 default=str。",
    },
    _ERR_PREFIX + "non_finite_float": {
        "zh": "字段 {path} 是 NaN/Infinity，不是合法 JSON 数值，迁移已拒绝。",
        "en": "Field {path} is NaN/Infinity, which is not a valid JSON number; "
              "migration refused.",
        "ja": "フィールド {path} は NaN/Infinity であり、有効な JSON 数値ではあり"
              "ません。移行を拒否しました。",
        "ko": "필드 {path}이(가) NaN/Infinity로 유효한 JSON 숫자가 아닙니다. "
              "마이그레이션을 거부했습니다.",
        "es": "El campo {path} es NaN/Infinity, que no es un número JSON válido; "
              "migración rechazada.",
        "fr": "Le champ {path} vaut NaN/Infinity, ce qui n'est pas un nombre JSON "
              "valide ; migration refusée.",
        "de": "Feld {path} ist NaN/Infinity und damit keine gültige JSON-Zahl; "
              "Migration abgelehnt.",
        "ru": "Поле {path} равно NaN/Infinity — это недопустимое число JSON; "
              "миграция отклонена.",
        "pt": "O campo {path} é NaN/Infinity, que não é um número JSON válido; "
              "migração recusada.",
        "zh-TW": "欄位 {path} 是 NaN/Infinity，不是合法 JSON 數值，遷移已拒絕。",
    },
    _ERR_PREFIX + "non_string_key": {
        "zh": "字段 {path} 的键不是字符串（{type}），JSON 对象键必须是字符串，"
              "迁移已拒绝。",
        "en": "The key at {path} is not a string ({type}); JSON object keys must be "
              "strings, migration refused.",
        "ja": "{path} のキーが文字列ではありません（{type}）。JSON オブジェクトの"
              "キーは文字列でなければならないため、移行を拒否しました。",
        "ko": "{path}의 키가 문자열이 아닙니다({type}). JSON 객체 키는 문자열이어야 "
              "하므로 마이그레이션을 거부했습니다.",
        "es": "La clave en {path} no es una cadena ({type}); las claves de un objeto "
              "JSON deben ser cadenas, migración rechazada.",
        "fr": "La clé à {path} n'est pas une chaîne ({type}) ; les clés d'objet JSON "
              "doivent être des chaînes, migration refusée.",
        "de": "Der Schlüssel bei {path} ist keine Zeichenkette ({type}); "
              "JSON-Objektschlüssel müssen Zeichenketten sein, Migration abgelehnt.",
        "ru": "Ключ в {path} не является строкой ({type}); ключи JSON-объекта должны "
              "быть строками, миграция отклонена.",
        "pt": "A chave em {path} não é uma string ({type}); chaves de objeto JSON "
              "devem ser strings, migração recusada.",
        "zh-TW": "欄位 {path} 的鍵不是字串（{type}），JSON 物件鍵必須是字串，"
                 "遷移已拒絕。",
    },
    _ERR_PREFIX + "version_invalid": {
        "zh": "快照的 schema_version 无法解析为整数（原始值 {value}），迁移已拒绝；"
              "不猜测版本。",
        "en": "The snapshot's schema_version cannot be parsed as an integer (raw "
              "value {value}); migration refused, the version is not guessed.",
        "ja": "スナップショットの schema_version を整数として解釈できません"
              "（元の値 {value}）。移行を拒否し、バージョンを推測しません。",
        "ko": "스냅샷의 schema_version을 정수로 해석할 수 없습니다(원본 값 {value}). "
              "마이그레이션을 거부하며 버전을 추측하지 않습니다.",
        "es": "No se puede interpretar schema_version como entero (valor original "
              "{value}); migración rechazada, no se adivina la versión.",
        "fr": "schema_version ne peut pas être interprété comme un entier (valeur "
              "d'origine {value}) ; migration refusée, la version n'est pas devinée.",
        "de": "schema_version lässt sich nicht als Ganzzahl lesen (Rohwert {value}); "
              "Migration abgelehnt, die Version wird nicht geraten.",
        "ru": "schema_version не удаётся разобрать как целое (исходное значение "
              "{value}); миграция отклонена, версия не угадывается.",
        "pt": "Não é possível interpretar schema_version como inteiro (valor "
              "original {value}); migração recusada, a versão não é adivinhada.",
        "zh-TW": "快照的 schema_version 無法解析為整數（原始值 {value}），遷移已拒絕；"
                 "不猜測版本。",
    },
    _ERR_PREFIX + "version_too_new": {
        "zh": "快照版本 {version} 高于本机支持的最新版本 {latest}，迁移已拒绝；"
              "请先升级本机，绝不降级改写。",
        "en": "Snapshot version {version} is newer than the supported latest "
              "{latest}; migration refused. Upgrade this device first — never "
              "rewrite downwards.",
        "ja": "スナップショットのバージョン {version} は本機が対応する最新 {latest} "
              "より新しいため、移行を拒否しました。先に本機を更新してください"
              "（ダウングレード書き換えは行いません）。",
        "ko": "스냅샷 버전 {version}이(가) 지원되는 최신 버전 {latest}보다 높아 "
              "마이그레이션을 거부했습니다. 먼저 이 기기를 업그레이드하세요"
              "(하향 재작성 금지).",
        "es": "La versión {version} de la instantánea es más nueva que la última "
              "admitida {latest}; migración rechazada. Actualiza este dispositivo "
              "primero; nunca se reescribe hacia abajo.",
        "fr": "La version {version} de l'instantané est plus récente que la dernière "
              "prise en charge {latest} ; migration refusée. Mettez à jour cet "
              "appareil d'abord, jamais de réécriture vers le bas.",
        "de": "Snapshot-Version {version} ist neuer als die unterstützte neueste "
              "{latest}; Migration abgelehnt. Dieses Gerät zuerst aktualisieren, "
              "niemals abwärts umschreiben.",
        "ru": "Версия снимка {version} новее поддерживаемой {latest}; миграция "
              "отклонена. Сначала обновите это устройство — перезапись вниз не "
              "выполняется.",
        "pt": "A versão {version} do instantâneo é mais nova que a última suportada "
              "{latest}; migração recusada. Atualize este dispositivo primeiro; "
              "nunca reescrevemos para baixo.",
        "zh-TW": "快照版本 {version} 高於本機支援的最新版本 {latest}，遷移已拒絕；"
                 "請先升級本機，絕不降級改寫。",
    },
    _ERR_PREFIX + "step_out_of_range": {
        "zh": "迁移步骤 {level} 不接受 v{version} 快照：逐级迁移禁止跳级/降级，"
              "请先补跑前一级。",
        "en": "Migration step {level} does not accept a v{version} snapshot: "
              "stepwise migration forbids skipping or downgrading; run the "
              "previous level first.",
        "ja": "移行ステップ {level} は v{version} のスナップショットを受け付けません。"
              "段階移行では飛ばし・降格は禁止です。前の段階を先に実行してください。",
        "ko": "마이그레이션 단계 {level}은(는) v{version} 스냅샷을 받지 않습니다. "
              "단계별 마이그레이션은 건너뛰기/하향을 금지하므로 이전 단계를 먼저 "
              "실행하세요.",
        "es": "El paso {level} no acepta una instantánea v{version}: la migración "
              "por etapas prohíbe saltar o degradar; ejecuta primero la etapa "
              "anterior.",
        "fr": "L'étape {level} n'accepte pas un instantané v{version} : la migration "
              "par étapes interdit de sauter ou de rétrograder ; exécutez d'abord "
              "l'étape précédente.",
        "de": "Migrationsschritt {level} akzeptiert keinen Snapshot v{version}: "
              "schrittweise Migration verbietet Überspringen und Rückstufung; "
              "zuerst die vorige Stufe ausführen.",
        "ru": "Шаг миграции {level} не принимает снимок v{version}: пошаговая "
              "миграция запрещает пропуск и понижение; сначала выполните "
              "предыдущий шаг.",
        "pt": "A etapa {level} não aceita um instantâneo v{version}: a migração por "
              "etapas proíbe pular ou rebaixar; execute a etapa anterior primeiro.",
        "zh-TW": "遷移步驟 {level} 不接受 v{version} 快照：逐級遷移禁止跳級/降級，"
                 "請先補跑前一級。",
    },
    _ERR_PREFIX + "bad_structure": {
        "zh": "字段 {path} 结构不合法（期望 {expected}），迁移已中止并回滚。",
        "en": "Field {path} has an invalid structure (expected {expected}); "
              "migration aborted and rolled back.",
        "ja": "フィールド {path} の構造が不正です（期待: {expected}）。移行を中止し、"
              "元に戻しました。",
        "ko": "필드 {path}의 구조가 올바르지 않습니다(기대: {expected}). "
              "마이그레이션을 중단하고 롤백했습니다.",
        "es": "La estructura del campo {path} no es válida (se esperaba "
              "{expected}); migración abortada y revertida.",
        "fr": "La structure du champ {path} est invalide (attendu : {expected}) ; "
              "migration interrompue et annulée.",
        "de": "Feld {path} hat eine ungültige Struktur (erwartet: {expected}); "
              "Migration abgebrochen und zurückgerollt.",
        "ru": "Структура поля {path} недопустима (ожидалось {expected}); миграция "
              "прервана и откачена.",
        "pt": "A estrutura do campo {path} é inválida (esperado {expected}); "
              "migração abortada e revertida.",
        "zh-TW": "欄位 {path} 結構不合法（期望 {expected}），遷移已中止並回滾。",
    },
    _ERR_PREFIX + "step_failed": {
        "zh": "迁移步骤 {level} 失败：{detail}；已整体回滚到原快照，"
              "不留半迁移对象。",
        "en": "Migration step {level} failed: {detail}; rolled back to the original "
              "snapshot, no half-migrated object remains.",
        "ja": "移行ステップ {level} が失敗しました: {detail}。元のスナップショットへ"
              "完全にロールバックし、中途半端な状態は残しません。",
        "ko": "마이그레이션 단계 {level} 실패: {detail}. 원본 스냅샷으로 전체 "
              "롤백했으며 반쯤 이전된 객체는 남지 않습니다.",
        "es": "Falló el paso de migración {level}: {detail}; se revirtió por "
              "completo al instantáneo original, sin objetos a medio migrar.",
        "fr": "L'étape de migration {level} a échoué : {detail} ; retour complet à "
              "l'instantané d'origine, aucun objet à moitié migré.",
        "de": "Migrationsschritt {level} fehlgeschlagen: {detail}; vollständig auf "
              "den ursprünglichen Snapshot zurückgerollt, kein halb migriertes "
              "Objekt.",
        "ru": "Шаг миграции {level} завершился ошибкой: {detail}; выполнен полный "
              "откат к исходному снимку, полумигрированных объектов нет.",
        "pt": "A etapa de migração {level} falhou: {detail}; revertido por completo "
              "para o instantâneo original, sem objetos meio migrados.",
        "zh-TW": "遷移步驟 {level} 失敗：{detail}；已整體回滾到原快照，"
                 "不留半遷移物件。",
    },
    _ERR_PREFIX + "output_not_json": {
        "zh": "迁移产物在 {path} 处出现非 JSON 原生的 {type}，已按失败回滚；"
              "迁移不得产出不可序列化对象。",
        "en": "The migration output contains non-JSON-native {type} at {path}; "
              "rolled back as a failure — migration must never emit "
              "unserialisable objects.",
        "ja": "移行結果の {path} に JSON ネイティブでない {type} が現れたため、"
              "失敗としてロールバックしました。移行はシリアライズ不能な"
              "オブジェクトを出してはなりません。",
        "ko": "마이그레이션 결과 {path}에 JSON 기본 형식이 아닌 {type}이(가) 있어 "
              "실패로 롤백했습니다. 마이그레이션은 직렬화 불가능한 객체를 만들면 "
              "안 됩니다.",
        "es": "La salida de la migración contiene {type} no nativo de JSON en "
              "{path}; se revirtió como fallo: la migración nunca debe emitir "
              "objetos no serializables.",
        "fr": "La sortie de migration contient {type}, non natif JSON, à {path} ; "
              "annulée comme un échec — une migration ne doit jamais produire "
              "d'objets non sérialisables.",
        "de": "Die Migrationsausgabe enthält bei {path} den Nicht-JSON-Typ {type}; "
              "als Fehler zurückgerollt — Migration darf niemals nicht "
              "serialisierbare Objekte erzeugen.",
        "ru": "В результате миграции в {path} появился не-JSON тип {type}; выполнен "
              "откат как при ошибке — миграция не должна создавать "
              "несериализуемые объекты.",
        "pt": "A saída da migração contém {type} não nativo de JSON em {path}; "
              "revertida como falha — a migração nunca deve emitir objetos não "
              "serializáveis.",
        "zh-TW": "遷移產物在 {path} 處出現非 JSON 原生的 {type}，已按失敗回滾；"
                 "遷移不得產出不可序列化物件。",
    },
    _WARN_PREFIX + "schema_version_missing": {
        "zh": "快照缺少 schema_version，按 v{version} 处理并记录本警告；"
              "不猜测为最新版。",
        "en": "The snapshot has no schema_version; treated as v{version} and this "
              "warning was logged — never guessed as the latest version.",
        "ja": "スナップショットに schema_version がないため v{version} として扱い、"
              "この警告を記録しました。最新版とは推測しません。",
        "ko": "스냅샷에 schema_version이 없어 v{version}으로 처리하고 이 경고를 "
              "기록했습니다. 최신 버전으로 추측하지 않습니다.",
        "es": "La instantánea no tiene schema_version; se trata como v{version} y "
              "se registra esta advertencia. Nunca se supone la última versión.",
        "fr": "L'instantané n'a pas de schema_version ; il est traité comme "
              "v{version} et cet avertissement est enregistré. Jamais supposé "
              "comme la dernière version.",
        "de": "Dem Snapshot fehlt schema_version; er wird als v{version} behandelt "
              "und diese Warnung protokolliert. Nie als neueste Version "
              "angenommen.",
        "ru": "В снимке нет schema_version; он обработан как v{version}, это "
              "предупреждение записано. Версия никогда не считается последней "
              "автоматически.",
        "pt": "O instantâneo não tem schema_version; tratado como v{version} e este "
              "aviso foi registrado. Nunca é suposto como a última versão.",
        "zh-TW": "快照缺少 schema_version，按 v{version} 處理並記錄本警告；"
                 "不猜測為最新版。",
    },
}

#: key 是否已并入 ``xlly_harness.i18n``（每 key 只探测一次，避免重复告警）。
_REGISTERED_WITH_I18N = {}


def _msg(key: str, **kw) -> str:
    """取文案：已合并 key 走 ``i18n.t``，未合并按当前语种回落本表，再回落 zh。"""
    known = _REGISTERED_WITH_I18N.get(key)
    if known is None:
        known = False
        try:
            from ..i18n import t as _t
            known = _t(key) != key
        except Exception:                                      # noqa: BLE001
            known = False
        _REGISTERED_WITH_I18N[key] = known
    if known:
        try:
            from ..i18n import t as _t
            text = _t(key, **kw)
            if text and text != key:
                return text
        except Exception:                                       # noqa: BLE001
            pass
    table = MESSAGES_L10N.get(key) or {}
    text = table.get(_current_lang()) or table.get("zh") or key
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text


def _current_lang() -> str:
    """当前语种；i18n 不可用时回落 zh（只用于文案，不影响迁移语义）。"""
    try:
        from ..i18n import current as _current
        return str(_current() or "zh")
    except Exception:                                           # noqa: BLE001
        return "zh"


def _short(value, limit: int = 80) -> str:
    """把任意值压成可放进错误文案的短字符串（不参与迁移语义）。"""
    try:
        text = repr(value)
    except Exception:                                           # noqa: BLE001
        text = "<unrepresentable>"
    if len(text) > limit:
        return text[:limit] + "…"
    return text


def _fail(code, *, cls=SnapshotError, path="", type_name="", expected="",
          level="", version=None, detail="", value=""):
    """构造结构化异常实例（文案只在此路径解析）。"""
    message = _msg(
        _ERR_PREFIX + code, path=path, type=type_name, expected=expected,
        level=level, version=version, latest=SCHEMA_VERSION, detail=detail,
        value=value,
    )
    return cls(message, code=code, path=path, type_name=type_name,
               expected=expected, level=level, version=version, detail=detail)


def _payload(exc) -> dict:
    """异常 → 纯 JSON 可序列化的结构化 error（``migrate`` 的第三元）。"""
    code = getattr(exc, "code", "snapshot_error")
    return {
        "code": code,
        "key": _ERR_PREFIX + code,
        "message": getattr(exc, "message", str(exc)),
        "path": getattr(exc, "path", ""),
        "type": getattr(exc, "type_name", ""),
        "expected": getattr(exc, "expected", ""),
        "level": getattr(exc, "level", ""),
        "version": getattr(exc, "version", None),
        "detail": getattr(exc, "detail", ""),
    }


# ── JSON 原生类型门 ──────────────────────────────────────────
def validate_json_native(value, path: str = "$") -> None:
    """校验 ``value`` 全部落在 JSON 原生类型内；不合法则抛 ``SnapshotTypeError``。

    递归深度上限 ``_MAX_DEPTH`` 同时兜住自引用结构（环不是 JSON，也不该被
    ``json.dumps`` 的 ``default=str`` 掩盖）。
    """
    stack = [(value, path, 0)]
    while stack:
        item, where, depth = stack.pop()
        if depth > _MAX_DEPTH:
            raise _fail("bad_structure", cls=SnapshotStructureError, path=where,
                        expected="nested depth <= %d and acyclic" % _MAX_DEPTH)
        if item is None or isinstance(item, (bool, str)):
            continue
        if isinstance(item, int):
            continue
        if isinstance(item, float):
            if not math.isfinite(item):
                raise _fail("non_finite_float", cls=SnapshotTypeError, path=where)
            continue
        if isinstance(item, dict):
            for key, child in item.items():
                if not isinstance(key, str):
                    raise _fail("non_string_key", cls=SnapshotTypeError,
                                path=where, type_name=type(key).__name__)
                stack.append((child, where + "." + key, depth + 1))
            continue
        if isinstance(item, list):
            for index, child in enumerate(item):
                stack.append((child, "%s[%d]" % (where, index), depth + 1))
            continue
        # set / bytes / tuple / datetime / Decimal / 自定义对象……一律结构化拒绝。
        raise _fail("non_json_type", cls=SnapshotTypeError, path=where,
                    type_name=type(item).__name__)


# ── 版本识别 ────────────────────────────────────────────────
def _parse_version(raw) -> int:
    """把 ``schema_version`` 解析成整数；无法解析就抛，绝不猜。"""
    if isinstance(raw, bool):
        raise _fail("version_invalid", cls=SnapshotVersionError,
                    value=_short(raw))
    if isinstance(raw, int):
        version = raw
    elif isinstance(raw, float):
        if not math.isfinite(raw) or raw != int(raw):
            raise _fail("version_invalid", cls=SnapshotVersionError,
                        value=_short(raw))
        version = int(raw)
    elif isinstance(raw, str):
        text = raw.strip().lower()
        if text.startswith("v"):
            text = text[1:]
        if not text.isdigit():
            raise _fail("version_invalid", cls=SnapshotVersionError,
                        value=_short(raw))
        version = int(text)
    else:
        raise _fail("version_invalid", cls=SnapshotVersionError,
                    value=_short(raw))
    if version < MIN_SCHEMA_VERSION:
        raise _fail("version_invalid", cls=SnapshotVersionError,
                    value=_short(raw))
    return version


def detect_version(snapshot, *, emit_warning: bool = True):
    """识别快照格式代数，返回 ``(version, warnings)``。

    缺失 ``schema_version``（或值为 ``None`` / 空串）一律视为 v1，并把**一条**
    warning 放进返回列表；``emit_warning=True`` 时同时经 stdlib ``warnings`` 发出。
    不崩、也不猜成最新版——猜测会让「旧格式被当新格式读」变成静默数据错位。
    """
    if not isinstance(snapshot, dict):
        raise _fail("not_a_mapping", cls=SnapshotTypeError,
                    type_name=type(snapshot).__name__)
    raw = snapshot.get("schema_version")
    if "schema_version" not in snapshot or raw is None or raw == "":
        warning = {
            "code": "schema_version_missing",
            "key": _WARN_PREFIX + "schema_version_missing",
            "message": _msg(_WARN_PREFIX + "schema_version_missing",
                            version=MIN_SCHEMA_VERSION),
            "version": MIN_SCHEMA_VERSION,
        }
        if emit_warning:
            warnings.warn(warning["message"], UserWarning, stacklevel=2)
        return MIN_SCHEMA_VERSION, [warning]
    return _parse_version(raw), []


def _require_version(snapshot, step_no: int, *, emit_warning: bool = True) -> int:
    """步骤自身的前置条件：只接受源版本或目标版本，越级直接拒绝。"""
    version, _warnings = detect_version(snapshot, emit_warning=emit_warning)
    if version in (step_no, step_no + 1):
        return version
    raise _fail("step_out_of_range", cls=SnapshotVersionError,
                level=_LEVEL_NAMES[step_no], version=version)


# ── 装配器：固定字段顺序 + 未知桶收口 ────────────────────────
def _merge_unknown(snapshot: dict, legacy_key: str = "") -> dict:
    """合并未知字段：旧桶（``extra``）先填，显式 ``_unknown`` 覆盖同名键。"""
    merged = {}
    if legacy_key:
        legacy = snapshot.get(legacy_key)
        if legacy is not None:
            if not isinstance(legacy, dict):
                raise _fail("bad_structure", cls=SnapshotStructureError,
                            path="$." + legacy_key, expected="dict")
            merged.update(copy.deepcopy(legacy))
    explicit = snapshot.get(UNKNOWN_BUCKET)
    if explicit is not None:
        if not isinstance(explicit, dict):
            raise _fail("bad_structure", cls=SnapshotStructureError,
                        path="$." + UNKNOWN_BUCKET, expected="dict")
        merged.update(copy.deepcopy(explicit))
    return merged


def _assemble(snapshot: dict, version: int, overrides: dict, unknown: dict,
              known: frozenset, defaults=None) -> dict:
    """按固定顺序装配新快照；不认识的顶层键先收进 ``unknown``。"""
    for key, value in snapshot.items():
        if key in known:
            continue
        if key in unknown:
            # 顶层未知键与桶内同名键冲突：拒绝而不是靠改名糊弄（改名会在下游
            # 制造一个没人认识的键），也不允许任选一边覆盖——两种做法都是丢数据。
            raise _fail("bad_structure", cls=SnapshotStructureError,
                        path="$." + key,
                        expected="unique key (not duplicated in %s)"
                                 % UNKNOWN_BUCKET)
        unknown[key] = value
    out = {"schema_version": version}
    for key in _FIELD_ORDER:
        if key in overrides:
            out[key] = overrides[key]
        elif key in snapshot:
            out[key] = snapshot[key]
        elif defaults and key in defaults:
            out[key] = copy.deepcopy(defaults[key])
    out[UNKNOWN_BUCKET] = unknown
    return out


def _normalize_message(message, index: int) -> dict:
    """单条消息归一：只做 ``role`` 的 strip+小写，不发明 content、不丢其他键。"""
    where = "$.messages[%d]" % index
    if not isinstance(message, dict):
        raise _fail("bad_structure", cls=SnapshotStructureError, path=where,
                    expected="dict")
    out = dict(message)
    role = out.get("role")
    if role is None:
        out["role"] = ""
    elif not isinstance(role, str):
        raise _fail("bad_structure", cls=SnapshotStructureError,
                    path=where + ".role", expected="str")
    else:
        out["role"] = role.strip().lower()
    return out


def _check_dict_fields(snapshot: dict) -> None:
    """已知 dict 字段结构校验；不合法的直接拒，不尝试猜测修复。"""
    for name in _DICT_FIELDS:
        if name in snapshot and not isinstance(snapshot[name], dict):
            raise _fail("bad_structure", cls=SnapshotStructureError,
                        path="$." + name, expected="dict")


# ── 逐级迁移（每级独立可调用、独立可测、幂等） ───────────────
def migrate_v1_to_v2(snapshot: dict, *, emit_warning: bool = True) -> dict:
    """v1 → v2：``history``→``messages``、``role`` 归一、未知键进 ``_unknown``。

    幂等：传入 v2 快照时原样深拷贝返回（不再改写一次）；传入 v3 抛
    ``SnapshotVersionError``，禁止用本步骤降级改写。缺 ``schema_version`` 时按 v1
    处理并记一条 warning（``emit_warning=False`` 供链式入口去重）。
    """
    validate_json_native(snapshot)
    if _require_version(snapshot, 1, emit_warning=emit_warning) == 2:
        return copy.deepcopy(snapshot)
    snap = copy.deepcopy(snapshot)
    _check_dict_fields(snap)
    unknown = _merge_unknown(snap, legacy_key="extra")

    history = snap.get("history")
    messages = snap.get("messages")
    if history is not None and messages is None:
        messages = history
    elif history is not None:
        # 两套都在：以 messages 为准，旧 history 原样留在未知桶，不静默丢弃。
        unknown["history"] = copy.deepcopy(history)
    if messages is None:
        messages = []
    if not isinstance(messages, list):
        raise _fail("bad_structure", cls=SnapshotStructureError,
                    path="$.messages", expected="list")
    normalized = [_normalize_message(item, i) for i, item in enumerate(messages)]
    return _assemble(snap, 2, {"messages": normalized}, unknown, _V1_KNOWN)


def migrate_v2_to_v3(snapshot: dict, *, emit_warning: bool = True) -> dict:
    """v2 → v3：逐条消息补 ``seq``，补齐续跑必需字段，``schema_version`` 写 3。

    幂等：传入 v3 快照时原样深拷贝返回；传入 v1 抛 ``SnapshotVersionError``
    （禁止跳级，必须先跑 ``migrate_v1_to_v2``）。
    """
    validate_json_native(snapshot)
    if _require_version(snapshot, 2, emit_warning=emit_warning) == 3:
        return copy.deepcopy(snapshot)
    snap = copy.deepcopy(snapshot)
    _check_dict_fields(snap)
    unknown = _merge_unknown(snap)

    messages = snap.get("messages", [])
    if not isinstance(messages, list):
        raise _fail("bad_structure", cls=SnapshotStructureError,
                    path="$.messages", expected="list")
    seq_messages = []
    for index, message in enumerate(messages):
        where = "$.messages[%d]" % index
        if not isinstance(message, dict):
            raise _fail("bad_structure", cls=SnapshotStructureError,
                        path=where, expected="dict")
        current = dict(message)
        seq = current.get("seq")
        if seq is None:
            current["seq"] = index
        elif isinstance(seq, bool) or not isinstance(seq, int):
            raise _fail("bad_structure", cls=SnapshotStructureError,
                        path=where + ".seq", expected="int")
        seq_messages.append(current)
    return _assemble(snap, 3, {"messages": seq_messages}, unknown, _V2_KNOWN,
                     defaults=_V3_DEFAULTS)


# ── 链式入口（唯一对外迁移入口） ─────────────────────────────
def migrate_verbose(snapshot):
    """逐级迁移并返回 ``(ok, snapshot, error, warnings)``。

    ``warnings`` 是警告 dict 列表（缺 ``schema_version`` 时恰好一条），同时经
    stdlib ``warnings`` 发出，便于日志侧统一收集。
    """
    notes = []
    try:
        validate_json_native(snapshot)
    except SnapshotTypeError as exc:
        return False, snapshot, _payload(exc), notes
    if not isinstance(snapshot, dict):
        exc = _fail("not_a_mapping", cls=SnapshotTypeError,
                    type_name=type(snapshot).__name__)
        return False, snapshot, _payload(exc), notes
    try:
        version, warns = detect_version(snapshot, emit_warning=False)
    except SnapshotVersionError as exc:
        return False, snapshot, _payload(exc), notes
    notes.extend(warns)
    for note in warns:
        warnings.warn(note["message"], UserWarning, stacklevel=2)

    if version == SCHEMA_VERSION:
        return True, copy.deepcopy(snapshot), None, notes
    if version > SCHEMA_VERSION:
        exc = _fail("version_too_new", cls=SnapshotVersionError, version=version)
        return False, copy.deepcopy(snapshot), _payload(exc), notes

    work = copy.deepcopy(snapshot)
    for step_no, step in ((1, migrate_v1_to_v2), (2, migrate_v2_to_v3)):
        if step_no < version:
            continue
        try:
            # warning 已在上面统一发出；步骤侧静默，避免同一缺失被记两次。
            work = step(work, emit_warning=False)
        except SnapshotError as exc:
            payload = _payload(exc)
            payload["level"] = payload.get("level") or _LEVEL_NAMES[step_no]
            return False, copy.deepcopy(snapshot), payload, notes
        except Exception as exc:                               # noqa: BLE001
            err = _fail("step_failed", level=_LEVEL_NAMES[step_no],
                        detail="%s: %s" % (type(exc).__name__, _short(exc, 200)))
            return False, copy.deepcopy(snapshot), _payload(err), notes

    try:
        validate_json_native(work)
    except SnapshotTypeError as exc:
        err = _fail("output_not_json", cls=SnapshotTypeError,
                    path=exc.path, type_name=exc.type_name,
                    detail=exc.code)
        return False, copy.deepcopy(snapshot), _payload(err), notes
    return True, work, None, notes


def migrate(snapshot):
    """把任意版本的会话快照逐级升到 ``SCHEMA_VERSION``，返回 ``(ok, snapshot, error)``。

    · 成功：``(True, 新快照, None)``；已是 v3 时返回输入深拷贝，逐字段相等；
    · 失败：``(False, 原快照深拷贝, 结构化 error)``——**整体回滚**，不存在半迁移对象；
    · 版本高于本机：直接拒绝（``version_too_new``），绝不降级改写；
    · 需要 warning 细节时用 ``migrate_verbose``（多返回一个 ``warnings`` 列表）。
    """
    ok, result, error, _notes = migrate_verbose(snapshot)
    return ok, result, error
