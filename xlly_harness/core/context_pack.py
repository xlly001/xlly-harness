# -*- coding: utf-8 -*-
"""跨设备交接的「上下文装箱」：三档归属 + 体积上界 + 可复算账本。

定位
----
`core/handoff_context` 管「交接触包里有什么」，本模块管**决定过程**：给定一批候选
条目，哪些必须进箱子、哪些可以丢、哪些根本不许进，以及箱子被撑爆时按什么顺序
降级。它不负责序列化，也不负责传输——只产出一份**可审计的分配结果**。

三档归属（显式枚举，不用 bool 顶替）
------------------------------------
  · :data:`KEEP_MUST`     必带；宁可整单失败也不许丢（丢了下游会拿到残缺上下文）；
  · :data:`KEEP_OPTIONAL` 可丢；装不下就先丢它，丢必须写进 ``dropped``；
  · :data:`KEEP_FORBIDDEN` 禁止入箱；密钥、本地绝对路径里的用户名段一类，属于
    「即使装得下也不能带」——它们不是体积问题，是安全问题。

`None` 与空清单是两件事
-----------------------
``must=None`` 表示调用方**漏传**了必带清单——这往往是接线错误，静默当成「没有必带
项」会让整段上下文被悄悄丢掉，所以直接抛 :class:`PackConfigError`。``must=()`` 才是
「我明确声明没有必带项」。``optional`` / ``forbidden`` 同理。

体积上界与账本
--------------
``limit_units`` 与 ``unit`` 必须显式传入（无默认值）。三种口径：``char`` / ``byte`` /
``item``。超出上界时**降级并记账**：可选条目进 ``dropped``（带 ``name`` / ``units`` /
``reason``），绝不静默截断。必带项超界则抛 :class:`PackError`，错误里带实测数字
（必带合计、可用上界、总上界、预留），不靠调用方自己再算一遍。

``reserved_units`` 是**分配前声明值**，不是分配后统计出的必带项占用：:func:`pack`
先读它算出 ``capacity = limit_units - reserved_units``，再开始分配；结果里的
``reserved_units`` 原样回显调用方传入的数，不会因为必带项实际只用了 4 单位就变成 4。
想知道必带项实际占用，看 ``packed`` 里 ``tier == "must"`` 的条目之和。

它在分配前就从 ``limit_units`` 里扣掉，并且计入 ``total_units``。于是恒等式

    packed_units + dropped_units + reserved_units == total_units

在任何口径下都成立，而不是事后凑出来的。``total_units`` 因此包含预留，条目本身的
合计单列为 ``declared_units``。

由此有一条硬结论：``total_units = declared_units + reserved_units``，而
``declared_units >= 0``，所以 ``total_units >= reserved_units`` **恒成立**——
「total 小于 reserved」不是一个需要夹取的边界，而是构造上无法出现的状态（要把
total 压到 reserved 以下，等于要求条目合计为负数）。真正会发生、也必须显式处理的是
另外两条：

  · ``reserved_units > limit_units``（预留比整个箱子还大）→ 抛
    :class:`PackConfigError`（``pack.err.reserve_exceeds``），既不静默通过，也不夹到
    ``limit_units``：预留超过容量说明调用方对额度的认知已经错了，替它做决定只会把
    错误藏起来；
  · ``reserved_units > declared_units``（外壳比货物还大）→ **合法**，不报错也不夹取。

一句话钉死：``reserved_units`` 约束的是**容器容量**，不是**内容量**；``reserved >
declared`` 属正常配置（外壳大于货物），不报错、不夹取。唯一需要报错的是
``reserved > limit_units``（外壳大于容器本身）。

确定性
------
分配前按 ``(TIER_RANK, name)`` 排序，输入顺序不影响结果；``PackResult.digest()`` 用
``json.dumps(..., sort_keys=True)`` 的 sha256 表示整份账本，同一输入两次装箱逐字节
相同。``dropped`` 的 ``reason`` 用稳定代号（``forbidden`` / ``over_limit``），本地化
文案由 :func:`describe_drop` 现取——这样换界面语言不会改变摘要。

边界与约束
----------
  · 纯标准库、零第三方依赖；
  · **不 import** ``os`` / 网络 / 时钟模块，也不接受 ``now`` 之外的隐式时间源（本模块
    根本不用时间；将来若需要，必须由调用方作为参数传入）；
  · 不引入「显示宽度」口径：``core`` 不许反向依赖 ``cli``，宽度折算应由 ``cli`` 层在
    调用前完成（宽度算法只有 ``cli.widths.dw`` 一份，不许在 core 里再写一套）；
  · 不使用 ``round()``：所有数值都是整数单位。
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Tuple

__all__ = [
    "Tier",
    "KEEP_MUST",
    "KEEP_OPTIONAL",
    "KEEP_FORBIDDEN",
    "TIER_RANK",
    "UNITS",
    "LANGS",
    "DROP_FORBIDDEN",
    "DROP_OVER_LIMIT",
    "Item",
    "PackResult",
    "PackError",
    "PackConfigError",
    "units_of",
    "pack",
    "describe_drop",
    "pack_text",
    "missing_texts",
    "message_table",
]


# ═══════════════════════════════════════════════════════════════════
# 三档归属
# ═══════════════════════════════════════════════════════════════════
class Tier(Enum):
    """条目的入箱资格。三档互斥，且**不能**退化成 bool（True/False 分不出「禁止」）。"""

    KEEP_MUST = "must"
    KEEP_OPTIONAL = "optional"
    KEEP_FORBIDDEN = "forbidden"


KEEP_MUST = Tier.KEEP_MUST
KEEP_OPTIONAL = Tier.KEEP_OPTIONAL
KEEP_FORBIDDEN = Tier.KEEP_FORBIDDEN

#: 排序键的第二半固定在 name，第一半就是这个 rank：必带先占额度，其次可选，
#: 禁止项永远排在最后（它们不参与分配，只进 dropped）。
TIER_RANK = {KEEP_MUST: 0, KEEP_OPTIONAL: 1, KEEP_FORBIDDEN: 2}

#: 三种计量口径。只有显式传入，没有默认值——默认值会让「按字节还是按条数」隐身。
UNITS = ("char", "byte", "item")

#: dropped 的稳定理由代号。不要写本地化文案进 reason：摘要要跨语言保持一致。
DROP_FORBIDDEN = "forbidden"
DROP_OVER_LIMIT = "over_limit"

_REASON_TEXT = {
    DROP_FORBIDDEN: "pack.reason.forbidden",
    DROP_OVER_LIMIT: "pack.reason.over_limit",
}


# ═══════════════════════════════════════════════════════════════════
# 词条（10 语种，随模块自带，不改 i18n_data）
# ═══════════════════════════════════════════════════════════════════
LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")
DEFAULT_LANG = "zh"

#: msg_key -> {lang: text}。占位符跨语种必须一致（测试会逐条核对）。
_MESSAGES: Dict[str, Dict[str, str]] = {
    "pack.err.missing_list": {
        "zh": "缺少 {field} 清单：None 表示调用方漏传；确实没有条目请显式传空元组 ()",
        "en": "Missing the {field} list: None means the caller forgot to pass it; pass an empty tuple () when there really are no items",
        "ja": "{field} リストがありません：None は呼び出し側の渡し忘れです。本当に項目がない場合は空のタプル () を明示してください",
        "ko": "{field} 목록이 없습니다: None은 호출 측이 전달하지 않았다는 뜻입니다. 항목이 정말 없다면 빈 튜플 ()을 명시하세요",
        "es": "Falta la lista {field}: None significa que quien llama olvidó pasarla; si de verdad no hay elementos, pasa una tupla vacía ()",
        "fr": "Liste {field} manquante : None signifie que l'appelant a oublié de la fournir ; s'il n'y a vraiment aucun élément, passez un tuple vide ()",
        "de": "Liste {field} fehlt: None bedeutet, dass der Aufrufer sie vergessen hat; wenn es wirklich keine Einträge gibt, ein leeres Tupel () übergeben",
        "ru": "Список {field} отсутствует: None означает, что вызывающая сторона забыла его передать; если элементов действительно нет, передайте пустой кортеж ()",
        "pt": "Falta a lista {field}: None significa que quem chamou esqueceu de passá-la; se realmente não houver itens, passe uma tupla vazia ()",
        "zh-TW": "缺少 {field} 清單：None 表示呼叫方漏傳；確實沒有項目請顯式傳空元組 ()",
    },
    "pack.err.bad_list": {
        "zh": "「{field}」必须是条目序列，收到 {kind}",
        "en": "\"{field}\" must be a sequence of items, got {kind}",
        "ja": "「{field}」は項目のシーケンスである必要があります（受け取った型: {kind}）",
        "ko": "\"{field}\"은(는) 항목 시퀀스여야 합니다(받은 형식: {kind})",
        "es": "\"{field}\" debe ser una secuencia de elementos; se recibió {kind}",
        "fr": "« {field} » doit être une séquence d'éléments ; reçu : {kind}",
        "de": "\"{field}\" muss eine Folge von Einträgen sein; erhalten: {kind}",
        "ru": "«{field}» должен быть последовательностью элементов; получено: {kind}",
        "pt": "\"{field}\" deve ser uma sequência de itens; recebido: {kind}",
        "zh-TW": "「{field}」必須是項目序列，收到 {kind}",
    },
    "pack.err.bad_item": {
        "zh": "「{field}」第 {index} 项必须是 Item，收到 {kind}",
        "en": "Item {index} of \"{field}\" must be an Item, got {kind}",
        "ja": "「{field}」の {index} 番目は Item である必要があります（受け取った型: {kind}）",
        "ko": "\"{field}\"의 {index}번째 항목은 Item이어야 합니다(받은 형식: {kind})",
        "es": "El elemento {index} de \"{field}\" debe ser un Item; se recibió {kind}",
        "fr": "L'élément {index} de « {field} » doit être un Item ; reçu : {kind}",
        "de": "Eintrag {index} von \"{field}\" muss ein Item sein; erhalten: {kind}",
        "ru": "Элемент {index} в «{field}» должен быть Item; получено: {kind}",
        "pt": "O item {index} de \"{field}\" deve ser um Item; recebido: {kind}",
        "zh-TW": "「{field}」第 {index} 項必須是 Item，收到 {kind}",
    },
    "pack.err.bad_name": {
        "zh": "「{field}」第 {index} 项的 name 必须是非空字符串，收到 {kind}",
        "en": "Item {index} of \"{field}\" must have a non-empty string name, got {kind}",
        "ja": "「{field}」の {index} 番目の name は空でない文字列である必要があります（受け取った型: {kind}）",
        "ko": "\"{field}\"의 {index}번째 name은 비어 있지 않은 문자열이어야 합니다(받은 형식: {kind})",
        "es": "El elemento {index} de \"{field}\" debe tener un name de cadena no vacío; se recibió {kind}",
        "fr": "L'élément {index} de « {field} » doit avoir un name de type chaîne non vide ; reçu : {kind}",
        "de": "Eintrag {index} von \"{field}\" braucht einen nicht leeren String als name; erhalten: {kind}",
        "ru": "У элемента {index} в «{field}» name должен быть непустой строкой; получено: {kind}",
        "pt": "O item {index} de \"{field}\" precisa de um name de texto não vazio; recebido: {kind}",
        "zh-TW": "「{field}」第 {index} 項的 name 必須是非空字串，收到 {kind}",
    },
    "pack.err.bad_text": {
        "zh": "条目 {name} 的 text 必须是字符串，收到 {kind}",
        "en": "The text of item {name} must be a string, got {kind}",
        "ja": "項目 {name} の text は文字列である必要があります（受け取った型: {kind}）",
        "ko": "항목 {name}의 text는 문자열이어야 합니다(받은 형식: {kind})",
        "es": "El text del elemento {name} debe ser una cadena; se recibió {kind}",
        "fr": "Le text de l'élément {name} doit être une chaîne ; reçu : {kind}",
        "de": "Der text von Eintrag {name} muss ein String sein; erhalten: {kind}",
        "ru": "text элемента {name} должен быть строкой; получено: {kind}",
        "pt": "O text do item {name} deve ser texto; recebido: {kind}",
        "zh-TW": "項目 {name} 的 text 必須是字串，收到 {kind}",
    },
    "pack.err.duplicate": {
        "zh": "条目名重复：{name}（三档共用一个命名空间）",
        "en": "Duplicate item name: {name} (all three tiers share one namespace)",
        "ja": "項目名が重複しています：{name}（3 つの区分は名前空間を共有します）",
        "ko": "항목 이름이 중복됩니다: {name}(세 구분이 하나의 이름 공간을 공유합니다)",
        "es": "Nombre de elemento duplicado: {name} (los tres niveles comparten un espacio de nombres)",
        "fr": "Nom d'élément en double : {name} (les trois niveaux partagent un même espace de noms)",
        "de": "Doppelter Eintragsname: {name} (alle drei Stufen teilen einen Namensraum)",
        "ru": "Повторяющееся имя элемента: {name} (все три уровня используют одно пространство имён)",
        "pt": "Nome de item duplicado: {name} (os três níveis compartilham um único espaço de nomes)",
        "zh-TW": "項目名稱重複：{name}（三檔共用一個命名空間）",
    },
    "pack.err.bad_unit": {
        "zh": "unit 只能是 char / byte / item，收到 {unit}",
        "en": "unit must be char / byte / item, got {unit}",
        "ja": "unit は char / byte / item のいずれかです（受け取った値: {unit}）",
        "ko": "unit은 char / byte / item 중 하나여야 합니다(받은 값: {unit})",
        "es": "unit debe ser char / byte / item; se recibió {unit}",
        "fr": "unit doit être char / byte / item ; reçu : {unit}",
        "de": "unit muss char / byte / item sein; erhalten: {unit}",
        "ru": "unit должен быть char / byte / item; получено: {unit}",
        "pt": "unit deve ser char / byte / item; recebido: {unit}",
        "zh-TW": "unit 只能是 char / byte / item，收到 {unit}",
    },
    "pack.err.bad_limit": {
        "zh": "limit_units 必须是非负整数，收到 {limit}",
        "en": "limit_units must be a non-negative integer, got {limit}",
        "ja": "limit_units は 0 以上の整数である必要があります（受け取った値: {limit}）",
        "ko": "limit_units는 0 이상의 정수여야 합니다(받은 값: {limit})",
        "es": "limit_units debe ser un entero no negativo; se recibió {limit}",
        "fr": "limit_units doit être un entier non négatif ; reçu : {limit}",
        "de": "limit_units muss eine nicht negative ganze Zahl sein; erhalten: {limit}",
        "ru": "limit_units должен быть неотрицательным целым; получено: {limit}",
        "pt": "limit_units deve ser um inteiro não negativo; recebido: {limit}",
        "zh-TW": "limit_units 必須是非負整數，收到 {limit}",
    },
    "pack.err.bad_reserved": {
        "zh": "reserved_units 必须是非负整数，收到 {reserved}",
        "en": "reserved_units must be a non-negative integer, got {reserved}",
        "ja": "reserved_units は 0 以上の整数である必要があります（受け取った値: {reserved}）",
        "ko": "reserved_units는 0 이상의 정수여야 합니다(받은 값: {reserved})",
        "es": "reserved_units debe ser un entero no negativo; se recibió {reserved}",
        "fr": "reserved_units doit être un entier non négatif ; reçu : {reserved}",
        "de": "reserved_units muss eine nicht negative ganze Zahl sein; erhalten: {reserved}",
        "ru": "reserved_units должен быть неотрицательным целым; получено: {reserved}",
        "pt": "reserved_units deve ser um inteiro não negativo; recebido: {reserved}",
        "zh-TW": "reserved_units 必須是非負整數，收到 {reserved}",
    },
    "pack.err.reserve_exceeds": {
        "zh": "预留 {reserved} 单位已超过上界 {limit} 单位，箱子连外壳都装不下",
        "en": "The reserve of {reserved} units exceeds the limit of {limit} units; not even the envelope fits",
        "ja": "予約 {reserved} 単位が上限 {limit} 単位を超えています。外枠すら入りません",
        "ko": "예약 {reserved} 단위가 상한 {limit} 단위를 초과합니다. 외피조차 들어가지 않습니다",
        "es": "La reserva de {reserved} unidades supera el límite de {limit} unidades; ni el sobre cabe",
        "fr": "La réserve de {reserved} unités dépasse la limite de {limit} unités ; même l'enveloppe ne tient pas",
        "de": "Die Reserve von {reserved} Einheiten übersteigt die Obergrenze von {limit} Einheiten; nicht einmal die Hülle passt",
        "ru": "Резерв {reserved} единиц превышает предел {limit} единиц; не помещается даже оболочка",
        "pt": "A reserva de {reserved} unidades excede o limite de {limit} unidades; nem o envelope cabe",
        "zh-TW": "預留 {reserved} 單位已超過上界 {limit} 單位，箱子連外殼都裝不下",
    },
    "pack.err.must_over_limit": {
        "zh": "必带项合计 {need} 单位 > 上界 {cap} 单位（总上界 {limit}，预留 {reserved}）；必带项不允许被丢弃",
        "en": "Must-keep items total {need} units > limit {cap} units (total limit {limit}, reserved {reserved}); must-keep items may never be dropped",
        "ja": "必帯項目の合計 {need} 単位 > 上限 {cap} 単位（総上限 {limit}、予約 {reserved}）。必帯項目は破棄できません",
        "ko": "필수 항목 합계 {need} 단위 > 상한 {cap} 단위(총 상한 {limit}, 예약 {reserved}). 필수 항목은 버릴 수 없습니다",
        "es": "Los elementos obligatorios suman {need} unidades > límite {cap} unidades (límite total {limit}, reserva {reserved}); los elementos obligatorios nunca se descartan",
        "fr": "Les éléments obligatoires totalisent {need} unités > limite {cap} unités (limite totale {limit}, réserve {reserved}) ; ils ne peuvent jamais être abandonnés",
        "de": "Pflichteinträge ergeben {need} Einheiten > Obergrenze {cap} Einheiten (Gesamt {limit}, Reserve {reserved}); Pflichteinträge dürfen nie verworfen werden",
        "ru": "Обязательные элементы дают {need} единиц > предел {cap} единиц (общий предел {limit}, резерв {reserved}); обязательные элементы нельзя отбрасывать",
        "pt": "Os itens obrigatórios somam {need} unidades > limite {cap} unidades (limite total {limit}, reserva {reserved}); itens obrigatórios nunca podem ser descartados",
        "zh-TW": "必帶項合計 {need} 單位 > 上界 {cap} 單位（總上界 {limit}，預留 {reserved}）；必帶項不允許被丟棄",
    },
    "pack.reason.forbidden": {
        "zh": "禁止入箱（密钥 / 本地绝对路径中的用户名段等）",
        "en": "Forbidden in the pack (secrets, the user-name segment of local absolute paths, etc.)",
        "ja": "箱に入れられません（鍵、ローカル絶対パス内のユーザー名部分など）",
        "ko": "박스에 넣을 수 없습니다(키, 로컬 절대 경로의 사용자 이름 구간 등)",
        "es": "Prohibido en la caja (claves, el segmento de nombre de usuario de rutas absolutas locales, etc.)",
        "fr": "Interdit dans le colis (clés, le segment de nom d'utilisateur des chemins absolus locaux, etc.)",
        "de": "Im Paket verboten (Schlüssel, der Benutzernamen-Abschnitt lokaler absoluter Pfade usw.)",
        "ru": "Запрещено класть в пакет (ключи, сегмент имени пользователя в локальных абсолютных путях и т. п.)",
        "pt": "Proibido na caixa (chaves, o trecho de nome de usuário de caminhos absolutos locais, etc.)",
        "zh-TW": "禁止入箱（金鑰 / 本機絕對路徑中的使用者名稱區段等）",
    },
    "pack.reason.over_limit": {
        "zh": "超出体积上界，已降级为不入箱",
        "en": "Over the size limit; downgraded to excluded from the pack",
        "ja": "サイズ上限を超えたため、箱に入れない形に降格しました",
        "ko": "크기 상한을 초과하여 박스에 넣지 않는 것으로 강등했습니다",
        "es": "Supera el límite de tamaño; degradado a excluido de la caja",
        "fr": "Dépasse la limite de taille ; déclassé en exclu du colis",
        "de": "Über der Größenobergrenze; herabgestuft zu aus dem Paket ausgeschlossen",
        "ru": "Превышен предел размера; понижено до исключения из пакета",
        "pt": "Acima do limite de tamanho; rebaixado para fora da caixa",
        "zh-TW": "超出體積上界，已降級為不入箱",
    },
    "pack.drop.line": {
        "zh": "丢弃 {name}（{units} 单位）：{reason}",
        "en": "Dropped {name} ({units} units): {reason}",
        "ja": "破棄 {name}（{units} 単位）：{reason}",
        "ko": "버림 {name}({units} 단위): {reason}",
        "es": "Descartado {name} ({units} unidades): {reason}",
        "fr": "Abandonné {name} ({units} unités) : {reason}",
        "de": "Verworfen {name} ({units} Einheiten): {reason}",
        "ru": "Отброшено {name} ({units} единиц): {reason}",
        "pt": "Descartado {name} ({units} unidades): {reason}",
        "zh-TW": "丟棄 {name}（{units} 單位）：{reason}",
    },
}


def pack_text(msg_key: str, lang: str = DEFAULT_LANG, **params: Any) -> str:
    """取本模块自带的词条并填充占位符。

    为什么叫 ``pack_text`` 而不是 ``t``：``t`` 是项目全局取词器
    （``xlly_harness.i18n.t``）的名字，core 层再定义一个同名函数，会让
    ``i18n_registry`` 的字面量扫描把本模块的**私有**词条误判成「未注册的全局 key」，
    也会让读者误以为它读的是全局词条表。本表随模块自带，与全局表刻意隔离。

    第一个形参叫 ``msg_key`` 而不是 ``key``——``key`` 在调用处语义太泛，容易被误读成
    字典键或快捷键。缺词条**显式抛** ``KeyError``，不静默返回空串；未知语种回落到
    ``zh``，与 ``xlly_harness.i18n`` 的既有行为一致。
    """
    if msg_key not in _MESSAGES:
        raise KeyError(msg_key)
    row = _MESSAGES[msg_key]
    text = row.get(lang) if isinstance(lang, str) else None
    if not text:
        text = row[DEFAULT_LANG]
    return text.format(**params) if params else text


def message_table() -> Dict[str, Dict[str, str]]:
    """返回词条表的浅拷贝，供测试/审计核对十语种覆盖（外部改动不会污染内部表）。"""
    return {msg_key: dict(row) for msg_key, row in _MESSAGES.items()}


def missing_texts() -> List[Tuple[str, str]]:
    """列出缺失的 ``(msg_key, lang)``；空列表 = 十语种齐全。"""
    return [(msg_key, lang) for msg_key, row in _MESSAGES.items()
            for lang in LANGS if not row.get(lang)]


# ═══════════════════════════════════════════════════════════════════
# 异常
# ═══════════════════════════════════════════════════════════════════
class PackError(Exception):
    """装箱失败。``msg_key`` / ``params`` 保留原始词条与实测数字，便于程序断言。"""

    def __init__(self, msg_key: str, lang: str = DEFAULT_LANG, **params: Any) -> None:
        self.msg_key = msg_key
        self.lang = lang
        self.params = dict(params)
        super().__init__(pack_text(msg_key, lang=lang, **params))


class PackConfigError(PackError):
    """调用方参数不合法：漏传清单、口径非法、条目结构错误、预留超界。"""


# ═══════════════════════════════════════════════════════════════════
# 数据结构
# ═══════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class Item:
    """一个候选条目。只有名字与正文；归属由它被放进哪个清单决定。"""

    name: str
    text: str = ""


@dataclass(frozen=True)
class PackResult:
    """一次装箱的完整账本。所有 *_units 都是整数，可直接做恒等式核对。"""

    unit: str
    limit_units: int
    reserved_units: int
    capacity_units: int
    packed: Tuple[Dict[str, Any], ...]
    dropped: Tuple[Dict[str, Any], ...]
    declared_units: int
    packed_units: int
    dropped_units: int
    total_units: int

    def to_dict(self) -> Dict[str, Any]:
        """转成纯 JSON 形状；``digest()`` 与跨设备传输都只认它。"""
        return {
            "unit": self.unit,
            "limit_units": self.limit_units,
            "reserved_units": self.reserved_units,
            "capacity_units": self.capacity_units,
            "packed": [dict(entry) for entry in self.packed],
            "dropped": [dict(entry) for entry in self.dropped],
            "declared_units": self.declared_units,
            "packed_units": self.packed_units,
            "dropped_units": self.dropped_units,
            "total_units": self.total_units,
        }

    def digest(self) -> str:
        """整份账本的 sha256：键排序 + 紧凑分隔，与字典插入顺序无关。"""
        blob = json.dumps(self.to_dict(), sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# ═══════════════════════════════════════════════════════════════════
# 计量
# ═══════════════════════════════════════════════════════════════════
def units_of(text: str, unit: str) -> int:
    """按口径计量一个条目。

    ``char`` 用真实 ``len()``，``byte`` 用真实 UTF-8 编码长度，``item`` 恒为 1（按条数）。
    不另写宽度算法：显示宽度不属于本模块口径（见模块 docstring）。
    """
    if unit == "char":
        return len(text)
    if unit == "byte":
        return len(text.encode("utf-8"))
    if unit == "item":
        return 1
    raise PackConfigError("pack.err.bad_unit", unit=repr(unit))


# ═══════════════════════════════════════════════════════════════════
# 内部校验 / 分配
# ═══════════════════════════════════════════════════════════════════
def _kind_of(value: Any) -> str:
    return "None" if value is None else type(value).__name__


def _bucket(value: Any, field: str, lang: str) -> Sequence:
    """校验清单本身；``None`` 与空序列在这里就分道扬镳。"""
    if value is None:
        raise PackConfigError("pack.err.missing_list", lang=lang, field=field)
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise PackConfigError("pack.err.bad_list", lang=lang, field=field,
                              kind=_kind_of(value))
    return value


def _check_count(value: Any, msg_key: str, field: str, lang: str) -> None:
    """非负整数校验。bool 是 int 的子类，必须显式排除，否则 True 会被当成 1。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise PackConfigError(msg_key, lang=lang, **{field: repr(value)})


def _collect(must: Sequence, optional: Sequence, forbidden: Sequence,
             unit: str, lang: str) -> List[Dict[str, Any]]:
    """把三个清单收敛成统一的记录表（含 tier 与 units），并做结构校验。"""
    records: List[Dict[str, Any]] = []
    seen = set()
    buckets = (("must", must, KEEP_MUST),
               ("optional", optional, KEEP_OPTIONAL),
               ("forbidden", forbidden, KEEP_FORBIDDEN))
    for field, seq, tier in buckets:
        for index, item in enumerate(seq):
            if not isinstance(item, Item):
                raise PackConfigError("pack.err.bad_item", lang=lang, field=field,
                                      index=index, kind=_kind_of(item))
            if not isinstance(item.name, str) or not item.name:
                raise PackConfigError("pack.err.bad_name", lang=lang, field=field,
                                      index=index, kind=_kind_of(item.name))
            if not isinstance(item.text, str):
                raise PackConfigError("pack.err.bad_text", lang=lang, name=item.name,
                                      kind=_kind_of(item.text))
            if item.name in seen:
                raise PackConfigError("pack.err.duplicate", lang=lang, name=item.name)
            seen.add(item.name)
            records.append({"name": item.name, "tier": tier,
                            "units": units_of(item.text, unit)})
    # 显式排序键：(档位, 名字)。输入顺序因此不影响分配结果。
    records.sort(key=lambda rec: (TIER_RANK[rec["tier"]], rec["name"]))
    return records


def _allocate(records: Sequence[Dict[str, Any]],
              capacity: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """贪心分配：必带全收，可选按排序顺序填到装不下为止，禁止项一律出局。"""
    packed: List[Dict[str, Any]] = []
    dropped: List[Dict[str, Any]] = []
    used = 0
    for rec in records:
        entry = {"name": rec["name"], "units": rec["units"],
                 "tier": rec["tier"].value}
        if rec["tier"] is KEEP_FORBIDDEN:
            entry["reason"] = DROP_FORBIDDEN
            dropped.append(entry)
        elif rec["tier"] is KEEP_MUST:
            packed.append(entry)
            used += rec["units"]
        elif used + rec["units"] <= capacity:
            packed.append(entry)
            used += rec["units"]
        else:
            entry["reason"] = DROP_OVER_LIMIT
            dropped.append(entry)
    return packed, dropped


# ═══════════════════════════════════════════════════════════════════
# 对外入口
# ═══════════════════════════════════════════════════════════════════
def pack(must: Sequence,
         optional: Sequence,
         *,
         limit_units: int,
         unit: str,
         reserved_units: int = 0,
         forbidden: Sequence = (),
         lang: str = DEFAULT_LANG) -> PackResult:
    """把候选条目装进箱子，返回可复算的账本。

    ``limit_units`` 与 ``unit`` **没有默认值**：口径必须由调用方说清楚。
    ``reserved_units`` 是给箱子外壳预留的额度，计入 ``total_units``，因此
    ``packed + dropped + reserved == total`` 恒成立。
    """
    must_seq = _bucket(must, "must", lang)
    optional_seq = _bucket(optional, "optional", lang)
    forbidden_seq = _bucket(forbidden, "forbidden", lang)
    if not isinstance(unit, str) or unit not in UNITS:
        raise PackConfigError("pack.err.bad_unit", lang=lang, unit=repr(unit))
    _check_count(limit_units, "pack.err.bad_limit", "limit", lang)
    _check_count(reserved_units, "pack.err.bad_reserved", "reserved", lang)
    if reserved_units > limit_units:
        raise PackConfigError("pack.err.reserve_exceeds", lang=lang,
                              reserved=reserved_units, limit=limit_units)

    records = _collect(must_seq, optional_seq, forbidden_seq, unit, lang)
    capacity = limit_units - reserved_units

    must_units = sum(rec["units"] for rec in records
                     if rec["tier"] is KEEP_MUST)
    if must_units > capacity:
        # 必带项绝不降级：这里必须失败，并且给出实测数字。
        raise PackError("pack.err.must_over_limit", lang=lang, need=must_units,
                        cap=capacity, limit=limit_units, reserved=reserved_units)

    packed, dropped = _allocate(records, capacity)
    declared = sum(rec["units"] for rec in records)
    packed_units = sum(entry["units"] for entry in packed)
    dropped_units = sum(entry["units"] for entry in dropped)
    return PackResult(
        unit=unit,
        limit_units=limit_units,
        reserved_units=reserved_units,
        capacity_units=capacity,
        packed=tuple(packed),
        dropped=tuple(dropped),
        declared_units=declared,
        packed_units=packed_units,
        dropped_units=dropped_units,
        total_units=declared + reserved_units,
    )


def describe_drop(entry: Dict[str, Any], lang: str = DEFAULT_LANG) -> str:
    """把一条 dropped 记录翻译成人话（``reason`` 是稳定代号，文案现取）。"""
    reason = entry.get("reason")
    msg_key = _REASON_TEXT.get(reason)
    reason_text = pack_text(msg_key, lang=lang) if msg_key else str(reason)
    return pack_text("pack.drop.line", lang=lang, name=entry.get("name", ""),
                     units=entry.get("units", 0), reason=reason_text)
