# -*- coding: utf-8 -*-
"""插件清单的结构化校验（纯函数：只校验，不加载插件、不执行插件代码）。

定位
----
本模块只回答一个问题：**这份清单能不能被接受、不接受时错在哪个字段**。
它不 import 插件、不 exec、不读文件、不写盘、不 print、不读时钟/环境变量，
清单以 ``dict`` 直接传入，因此同一输入在任何时刻、任何机器上都得到同一结果。

清单 schema（本模块当前接受的形态）::

    {
      "name":         "translate_plugin",        # 必填，标识符
      "version":      "1.10",                    # 必填，点分数字版本
      "entry_points": [                          # 必填，数组（可为空数组）
          {"name": "translate", "target": "pkg.mod:translate"}
      ],
      "capabilities": {                          # 可选，对象（可为空对象）
          "translate": {"params": ["text", "target_lang"]}
      }
    }

错误用三元组 ``(code, path, message)`` 表达，``path`` 精确到字段，
例如 ``capabilities.translate.params[2]``；空字符串 ``""`` 表示整份清单。

稳定错误码（调用方按 code 分支，不按 message 分支）
------------------------------------------------
==========================  ==========================================
``missing_field``           必填字段未声明（缺键，或值为 ``None``）
``type_mismatch``           类型不符（含空字符串 target / 空参数名）
``invalid_identifier``      name / entry point 名 / capability 名不合法
``duplicate_entry_point``   entry point 名重复（报在后出现的位置）
``zero_version``            版本为 0.0.0（含 0 / 0.0）
``negative_version``        版本段含负数
``bad_version``             版本不是 1~3 段点分数字
``unknown_field``           未知字段（fail-closed，默认拒绝）
==========================  ==========================================

两条口径（本项目反复踩过，这里各钉一条断言）
--------------------------------------------
1. **版本必须按整数元组比较**。字符串口径下 ``"1.10" < "1.9"``（逐字符比，
   ``'1' < '9'``），整数元组口径下 ``(1, 10, 0) > (1, 9, 0)``。本模块一律用
   ``(major, minor, patch)``，比较入口是 :func:`compare_versions`。
2. **``None`` 是「未声明」，``[]`` / ``{}`` 是「声明为空」，两者不可互换**。
   例如 ``capabilities`` 缺键 → 归一化结果里是 ``None``；``capabilities: {}``
   → 归一化结果里是 ``{}``。``entry_points`` 因为是必填，``None`` 报
   ``missing_field``、``[]`` 合法且归一化为 ``()``。

未知字段（fail-closed）
----------------------
顶层、entry point 对象、capability 对象里的未知键默认各报一条
``unknown_field``；显式传 ``allow_extra=True`` 才放行，放行的键按
「精确路径 → 原值」收进结果的 ``_unknown``，**原值不改写、不丢弃**
（``"entry_points[0].extra"`` 这样的嵌套路径也在同一张表里）。

国际化
------
用户可见文案不在这里写死分支，而是按 code 取词条：
``core.plugin_manifest.error.<code>``（见 :data:`MESSAGE_KEY_PREFIX`）。
``_MESSAGES`` 是十语种词条在同文件内的落点，词条块与 `i18n` 正式目录一致；
本模块不读语言配置，语言由调用方显式传 ``lang``（默认 ``zh``），
这样「纯函数」与「可本地化」不冲突。

行数纪律
--------
``tests/code_budget_test.py``：单文件 ≤1200 行、单函数 ≤120 行。本文件当前
在 500 行以内；新增规则请优先拆成独立 helper，不要靠压缩注释腾空间。

当前状态
--------
2026-11-10 新建，**尚无生产调用方**，只有 ``tests/plugin_manifest_test.py``
覆盖；接入插件加载器前，本模块不改变任何既有插件行为。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Dict, NamedTuple, Optional, Tuple

__all__ = [
    "CAPABILITY_FIELDS",
    "ENTRY_POINT_FIELDS",
    "ERR_BAD_VERSION",
    "ERR_DUPLICATE_ENTRY_POINT",
    "ERR_INVALID_IDENTIFIER",
    "ERR_MISSING_FIELD",
    "ERR_NEGATIVE_VERSION",
    "ERR_TYPE_MISMATCH",
    "ERR_UNKNOWN_FIELD",
    "ERR_ZERO_VERSION",
    "IDENTIFIER_PATTERN",
    "KNOWN_FIELDS",
    "MESSAGE_KEY_PREFIX",
    "MESSAGE_LANGS",
    "REQUIRED_FIELDS",
    "ValidationError",
    "ValidationResult",
    "compare_versions",
    "message_key",
    "parse_version",
    "render_message",
    "validate_manifest",
]

# ── 稳定错误码（对外契约，改名等于破坏调用方分支） ────────────────────
ERR_MISSING_FIELD = "missing_field"
ERR_TYPE_MISMATCH = "type_mismatch"
ERR_INVALID_IDENTIFIER = "invalid_identifier"
ERR_DUPLICATE_ENTRY_POINT = "duplicate_entry_point"
ERR_ZERO_VERSION = "zero_version"
ERR_NEGATIVE_VERSION = "negative_version"
ERR_BAD_VERSION = "bad_version"
ERR_UNKNOWN_FIELD = "unknown_field"

#: 词条 key 前缀：完整 key = ``core.plugin_manifest.error.<code>``
MESSAGE_KEY_PREFIX = "core.plugin_manifest.error."

#: 预设语种（与项目 i18n 目录保持同一集合；顺序固定，便于逐语种核对）
MESSAGE_LANGS = ("zh", "zh-TW", "en", "ja", "ko", "es", "fr", "de", "ru", "pt")

#: 顶层已知字段；顺序即校验顺序
KNOWN_FIELDS = ("name", "version", "entry_points", "capabilities")
#: 必填字段（capabilities 可选）
REQUIRED_FIELDS = ("name", "version", "entry_points")
#: entry point 对象允许的键
ENTRY_POINT_FIELDS = ("name", "target")
#: capability 对象允许的键
CAPABILITY_FIELDS = ("params",)

#: 标识符：字母开头，后续字母/数字/下划线。entry point 与 capability 同名规则。
IDENTIFIER_PATTERN = r"^[A-Za-z][A-Za-z0-9_]*$"
_IDENT_RE = re.compile(IDENTIFIER_PATTERN)
_VERSION_PART_RE = re.compile(r"^-?[0-9]+$")

#: 十语种词条。占位符跨语种一致：{path} / {expected} / {actual} / {value}。
#: 未用到的占位符允许缺省（格式化时由调用方统一补齐，缺失不报错）。
_MESSAGES: Dict[str, Dict[str, str]] = {
    ERR_MISSING_FIELD: {
        "zh": "{path} 是必填字段",
        "zh-TW": "{path} 是必填欄位",
        "en": "{path} is a required field",
        "ja": "{path} は必須項目です",
        "ko": "{path}은(는) 필수 항목입니다",
        "es": "{path} es un campo obligatorio",
        "fr": "{path} est un champ obligatoire",
        "de": "{path} ist ein Pflichtfeld",
        "ru": "{path} — обязательное поле",
        "pt": "{path} é um campo obrigatório",
    },
    ERR_TYPE_MISMATCH: {
        "zh": "{path} 必须是 {expected}，实际为 {actual}",
        "zh-TW": "{path} 必須是 {expected}，實際為 {actual}",
        "en": "{path} must be {expected}, got {actual}",
        "ja": "{path} は {expected} である必要があります（実際: {actual}）",
        "ko": "{path}은(는) {expected}이어야 합니다(실제: {actual})",
        "es": "{path} debe ser {expected}; se recibió {actual}",
        "fr": "{path} doit être {expected} ; reçu : {actual}",
        "de": "{path} muss {expected} sein, erhalten: {actual}",
        "ru": "{path} должен быть {expected}, получено: {actual}",
        "pt": "{path} deve ser {expected}; recebido: {actual}",
    },
    ERR_INVALID_IDENTIFIER: {
        "zh": "{path} 不是合法标识符：{value}",
        "zh-TW": "{path} 不是合法識別碼：{value}",
        "en": "{path} is not a valid identifier: {value}",
        "ja": "{path} は有効な識別子ではありません: {value}",
        "ko": "{path}은(는) 올바른 식별자가 아닙니다: {value}",
        "es": "{path} no es un identificador válido: {value}",
        "fr": "{path} n'est pas un identifiant valide : {value}",
        "de": "{path} ist kein gültiger Bezeichner: {value}",
        "ru": "{path} не является допустимым идентификатором: {value}",
        "pt": "{path} não é um identificador válido: {value}",
    },
    ERR_DUPLICATE_ENTRY_POINT: {
        "zh": "{path} 处 entry point 名称重复：{value}",
        "zh-TW": "{path} 處 entry point 名稱重複：{value}",
        "en": "duplicate entry point name at {path}: {value}",
        "ja": "{path} で entry point 名が重複しています: {value}",
        "ko": "{path}에서 entry point 이름이 중복됩니다: {value}",
        "es": "nombre de entry point duplicado en {path}: {value}",
        "fr": "nom d'entry point en double à {path} : {value}",
        "de": "doppelter Entry-Point-Name bei {path}: {value}",
        "ru": "повторяющееся имя entry point в {path}: {value}",
        "pt": "nome de entry point duplicado em {path}: {value}",
    },
    ERR_ZERO_VERSION: {
        "zh": "{path} 不允许为 0.0.0",
        "zh-TW": "{path} 不允許為 0.0.0",
        "en": "{path} must not be 0.0.0",
        "ja": "{path} に 0.0.0 は指定できません",
        "ko": "{path}에 0.0.0을 사용할 수 없습니다",
        "es": "{path} no puede ser 0.0.0",
        "fr": "{path} ne peut pas être 0.0.0",
        "de": "{path} darf nicht 0.0.0 sein",
        "ru": "{path} не может быть 0.0.0",
        "pt": "{path} não pode ser 0.0.0",
    },
    ERR_NEGATIVE_VERSION: {
        "zh": "{path} 不允许包含负数版本段：{value}",
        "zh-TW": "{path} 不允許包含負數版本段：{value}",
        "en": "{path} must not contain negative components: {value}",
        "ja": "{path} に負のバージョン要素は指定できません: {value}",
        "ko": "{path}에는 음수 버전 요소를 사용할 수 없습니다: {value}",
        "es": "{path} no puede contener componentes negativos: {value}",
        "fr": "{path} ne peut pas contenir de composants négatifs : {value}",
        "de": "{path} darf keine negativen Bestandteile enthalten: {value}",
        "ru": "{path} не может содержать отрицательные компоненты: {value}",
        "pt": "{path} não pode conter componentes negativos: {value}",
    },
    ERR_BAD_VERSION: {
        "zh": "{path} 必须是点分数字版本号：{value}",
        "zh-TW": "{path} 必須是點分數字版本號：{value}",
        "en": "{path} must be a dotted numeric version: {value}",
        "ja": "{path} はドット区切りの数値バージョンである必要があります: {value}",
        "ko": "{path}은(는) 점으로 구분된 숫자 버전이어야 합니다: {value}",
        "es": "{path} debe ser una versión numérica con puntos: {value}",
        "fr": "{path} doit être une version numérique pointée : {value}",
        "de": "{path} muss eine punktierte numerische Version sein: {value}",
        "ru": "{path} должен быть числовой версией с точками: {value}",
        "pt": "{path} deve ser uma versão numérica com pontos: {value}",
    },
    ERR_UNKNOWN_FIELD: {
        "zh": "未知字段 {path}（传入 allow_extra=True 可保留）",
        "zh-TW": "未知欄位 {path}（傳入 allow_extra=True 可保留）",
        "en": "unknown field {path} (pass allow_extra=True to keep it)",
        "ja": "不明なフィールド {path}（allow_extra=True で保持できます）",
        "ko": "알 수 없는 필드 {path}(allow_extra=True로 유지할 수 있음)",
        "es": "campo desconocido {path} (use allow_extra=True para conservarlo)",
        "fr": "champ inconnu {path} (passez allow_extra=True pour le conserver)",
        "de": "unbekanntes Feld {path} (mit allow_extra=True beibehalten)",
        "ru": "неизвестное поле {path} (передайте allow_extra=True, чтобы сохранить)",
        "pt": "campo desconhecido {path} (use allow_extra=True para mantê-lo)",
    },
}


class ValidationError(NamedTuple):
    """一条结构化错误：``(code, path, message)``，可三元组解包。"""

    code: str
    path: str
    message: str


class ValidationResult(NamedTuple):
    """校验结果。

    ``ok`` 为真时 ``value`` 是归一化后的新 dict（不含调用方的键）；
    为假时 ``value`` 恒为 ``None``（fail-closed，不返回半成品）。
    """

    ok: bool
    errors: Tuple[ValidationError, ...]
    value: Optional[Dict[str, Any]]

    def codes(self) -> Tuple[str, ...]:
        """按出现顺序返回错误码，方便调用方做分支（不解析 message）。"""
        return tuple(err.code for err in self.errors)


def message_key(code: str) -> str:
    """错误码 → i18n 词条 key，例如 ``core.plugin_manifest.error.missing_field``。"""
    return MESSAGE_KEY_PREFIX + code


def render_message(
    code: str,
    path: str,
    *,
    lang: str = "zh",
    expected: str = "",
    actual: str = "",
    value: Any = "",
) -> str:
    """按 code + lang 渲染文案；未知语种回落到 ``en`` → ``zh`` → code 本身。"""
    item = _MESSAGES.get(code) or {}
    text = item.get(lang) or item.get("en") or item.get("zh") or code
    return text.format(path=path, expected=expected, actual=actual, value=value)


def _err(code: str, path: str, lang: str, **fields: Any) -> ValidationError:
    return ValidationError(code, path, render_message(code, path, lang=lang, **fields))


def _type_name(value: Any) -> str:
    """给「类型不符」用的可读类型名（不依赖 repr，避免长对象进日志）。"""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, str):
        return "string"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, (list, tuple)):
        return "array"
    if isinstance(value, Mapping):
        return "object"
    return type(value).__name__


# ── 版本：唯一口径是 (major, minor, patch) 整数元组 ───────────────────
def _classify_version(text: str) -> Tuple[Optional[str], Optional[Tuple[int, int, int]]]:
    """把已 strip 的版本串分类成 ``(错误码或 None, 三元组或 None)``。"""
    if not text:
        return ERR_BAD_VERSION, None
    parts = text.split(".")
    if not 1 <= len(parts) <= 3:
        return ERR_BAD_VERSION, None
    if not all(_VERSION_PART_RE.match(part) for part in parts):
        return ERR_BAD_VERSION, None
    # 显式负号即「负版本」：`-0` 也带负号，按负版本拒绝，而不是按 0.0.0 处理。
    if any(part.startswith("-") for part in parts):
        return ERR_NEGATIVE_VERSION, None
    numbers = [int(part) for part in parts]
    while len(numbers) < 3:
        numbers.append(0)
    if numbers == [0, 0, 0]:
        return ERR_ZERO_VERSION, (0, 0, 0)
    return None, (numbers[0], numbers[1], numbers[2])


def parse_version(text: Any) -> Optional[Tuple[int, int, int]]:
    """版本串 → ``(major, minor, patch)``；语法非法或含负数返回 ``None``。

    ``"1"`` / ``"1.9"`` 按缺省段补 0；``"0.0.0"`` 语法合法，返回
    ``(0, 0, 0)`` —— 「0.0.0 不许出现在清单里」是校验规则，不是解析规则，
    由 :func:`validate_manifest` 报 ``zero_version``。
    """
    if not isinstance(text, str):
        return None
    code, parsed = _classify_version(text.strip())
    if code in (ERR_BAD_VERSION, ERR_NEGATIVE_VERSION):
        return None
    return parsed


def _as_version_tuple(raw: Any) -> Optional[Tuple[int, int, int]]:
    """接受版本串或 1~3 个非负整数组成的序列，统一成三元组。"""
    if isinstance(raw, str):
        return parse_version(raw)
    if isinstance(raw, (list, tuple)):
        if not 1 <= len(raw) <= 3:
            return None
        numbers = []
        for part in raw:
            if isinstance(part, bool) or not isinstance(part, int) or part < 0:
                return None
            numbers.append(part)
        while len(numbers) < 3:
            numbers.append(0)
        return (numbers[0], numbers[1], numbers[2])
    return None


def compare_versions(left: Any, right: Any) -> Optional[int]:
    """按整数元组比较：左小于右返回 -1、相等 0、大于 1；无法解析返回 ``None``。

    反例：字符串口径下 ``"1.10" < "1.9"`` 为真，那是逐字符比较的陷阱；
    本函数对 ``"1.10"`` 得到 ``(1, 10, 0)``，因此返回 1。
    """
    left_tuple = _as_version_tuple(left)
    right_tuple = _as_version_tuple(right)
    if left_tuple is None or right_tuple is None:
        return None
    return (left_tuple > right_tuple) - (left_tuple < right_tuple)


# ── 各字段校验：每个 helper 返回 (归一化值, 错误列表) ──────────────────
def _absent(container: Mapping, key: str) -> bool:
    """``None`` 与缺键等价，都算「未声明」；``[]`` / ``{}`` 是「声明为空」。"""
    return key not in container or container[key] is None


def _check_name(manifest: Mapping, lang: str):
    if _absent(manifest, "name"):
        return None, [_err(ERR_MISSING_FIELD, "name", lang)]
    value = manifest["name"]
    if not isinstance(value, str):
        return None, [_err(ERR_TYPE_MISMATCH, "name", lang,
                           expected="string", actual=_type_name(value))]
    if not _IDENT_RE.match(value):
        return None, [_err(ERR_INVALID_IDENTIFIER, "name", lang, value=value)]
    return value, []


def _check_version(manifest: Mapping, lang: str):
    if _absent(manifest, "version"):
        return None, None, [_err(ERR_MISSING_FIELD, "version", lang)]
    raw = manifest["version"]
    if not isinstance(raw, str):
        return None, None, [_err(ERR_TYPE_MISMATCH, "version", lang,
                                  expected="string", actual=_type_name(raw))]
    text = raw.strip()
    code, parsed = _classify_version(text)
    if code:
        return None, None, [_err(code, "version", lang, value=text)]
    return text, parsed, []


def _check_entry_point_name(item: Mapping, path: str, seen: Dict[str, str], lang: str):
    field = path + ".name"
    if _absent(item, "name"):
        return None, [_err(ERR_MISSING_FIELD, field, lang)]
    name = item["name"]
    if not isinstance(name, str):
        return None, [_err(ERR_TYPE_MISMATCH, field, lang,
                           expected="string", actual=_type_name(name))]
    if not _IDENT_RE.match(name):
        return None, [_err(ERR_INVALID_IDENTIFIER, field, lang, value=name)]
    if name in seen:
        return None, [_err(ERR_DUPLICATE_ENTRY_POINT, field, lang, value=name)]
    seen[name] = field
    return name, []


def _check_entry_point_target(item: Mapping, path: str, lang: str):
    field = path + ".target"
    if _absent(item, "target"):
        return None, [_err(ERR_MISSING_FIELD, field, lang)]
    target = item["target"]
    if not isinstance(target, str) or not target.strip():
        return None, [_err(ERR_TYPE_MISMATCH, field, lang,
                           expected="non-empty string",
                           actual=_type_name(target))]
    return target, []


def _note_unknown(container: Mapping, allowed: Tuple[str, ...], prefix: str,
                  lang: str, allow_extra: bool, bucket: Dict[str, Any],
                  errors: list) -> None:
    """未知键：默认报错；``allow_extra=True`` 时按精确路径收进 ``bucket``。"""
    for key in sorted(container, key=lambda item: str(item)):
        if key in allowed:
            continue
        path = ("%s.%s" % (prefix, key)) if prefix else str(key)
        if allow_extra:
            bucket[path] = container[key]
        else:
            errors.append(_err(ERR_UNKNOWN_FIELD, path, lang))


def _check_entry_points(manifest: Mapping, lang: str, allow_extra: bool,
                        unknown: Dict[str, Any]):
    if _absent(manifest, "entry_points"):
        return None, [_err(ERR_MISSING_FIELD, "entry_points", lang)]
    raw = manifest["entry_points"]
    if isinstance(raw, (str, bytes)) or not isinstance(raw, (list, tuple)):
        return None, [_err(ERR_TYPE_MISMATCH, "entry_points", lang,
                           expected="array", actual=_type_name(raw))]
    out, errors, seen = [], [], {}
    for index, item in enumerate(raw):
        path = "entry_points[%d]" % index
        if not isinstance(item, Mapping):
            errors.append(_err(ERR_TYPE_MISMATCH, path, lang,
                               expected="object", actual=_type_name(item)))
            continue
        name, name_errors = _check_entry_point_name(item, path, seen, lang)
        target, target_errors = _check_entry_point_target(item, path, lang)
        errors.extend(name_errors)
        errors.extend(target_errors)
        _note_unknown(item, ENTRY_POINT_FIELDS, path, lang, allow_extra,
                      unknown, errors)
        if name is not None and target is not None:
            out.append({"name": name, "target": target})
    return tuple(out), errors


def _check_params(spec: Mapping, path: str, lang: str):
    field = path + ".params"
    if _absent(spec, "params"):
        return None, []
    raw = spec["params"]
    if isinstance(raw, (str, bytes)) or not isinstance(raw, (list, tuple)):
        return None, [_err(ERR_TYPE_MISMATCH, field, lang,
                           expected="array", actual=_type_name(raw))]
    out, errors = [], []
    for index, param in enumerate(raw):
        item_path = "%s[%d]" % (field, index)
        if not isinstance(param, str) or not param.strip():
            errors.append(_err(ERR_TYPE_MISMATCH, item_path, lang,
                               expected="non-empty string",
                               actual=_type_name(param)))
            continue
        out.append(param)
    return tuple(out), errors


def _check_capabilities(manifest: Mapping, lang: str, allow_extra: bool,
                        unknown: Dict[str, Any]):
    if _absent(manifest, "capabilities"):
        return None, []
    raw = manifest["capabilities"]
    if not isinstance(raw, Mapping):
        return None, [_err(ERR_TYPE_MISMATCH, "capabilities", lang,
                           expected="object", actual=_type_name(raw))]
    out, errors = {}, []
    for key in sorted(raw, key=lambda item: str(item)):
        name = str(key)
        path = "capabilities." + name
        if not isinstance(key, str) or not _IDENT_RE.match(key):
            errors.append(_err(ERR_INVALID_IDENTIFIER, path, lang, value=name))
        spec = raw[key]
        if not isinstance(spec, Mapping):
            errors.append(_err(ERR_TYPE_MISMATCH, path, lang,
                               expected="object", actual=_type_name(spec)))
            continue
        params, params_errors = _check_params(spec, path, lang)
        errors.extend(params_errors)
        _note_unknown(spec, CAPABILITY_FIELDS, path, lang, allow_extra,
                      unknown, errors)
        normalized = {}
        if params is not None:
            normalized["params"] = params
        out[name] = normalized
    return out, errors


def validate_manifest(manifest: Any, *, allow_extra: bool = False,
                      lang: str = "zh") -> ValidationResult:
    """校验一份插件清单，返回结构化结果；**不加载、不执行任何插件代码**。

    参数
    ----
    manifest
        待校验的清单（``dict`` 或任意 ``Mapping``）。不会修改入参。
    allow_extra
        默认 ``False``：未知字段一律报 ``unknown_field``（fail-closed）。
        传 ``True`` 放行，并把「精确路径 → 原值」收进 ``value["_unknown"]``。
    lang
        文案语种（十语种之一），默认 ``zh``；不读环境变量，由调用方决定。

    返回
    ----
    :class:`ValidationResult`。``ok`` 为假时 ``value`` 是 ``None``；
    ``errors`` 每条都是可解包的三元组 ``(code, path, message)``。
    """
    errors: list = []
    if not isinstance(manifest, Mapping):
        errors.append(_err(ERR_TYPE_MISMATCH, "", lang,
                           expected="object", actual=_type_name(manifest)))
        return ValidationResult(False, tuple(errors), None)

    name, name_errors = _check_name(manifest, lang)
    errors.extend(name_errors)
    version, version_tuple, version_errors = _check_version(manifest, lang)
    errors.extend(version_errors)
    unknown: Dict[str, Any] = {}
    entry_points, entry_errors = _check_entry_points(
        manifest, lang, allow_extra, unknown)
    errors.extend(entry_errors)
    capabilities, capability_errors = _check_capabilities(
        manifest, lang, allow_extra, unknown)
    errors.extend(capability_errors)
    _note_unknown(manifest, KNOWN_FIELDS, "", lang, allow_extra, unknown, errors)

    if errors:
        return ValidationResult(False, tuple(errors), None)
    value: Dict[str, Any] = {
        "name": name,
        "version": version,
        "version_tuple": version_tuple,
        "entry_points": entry_points,
        "capabilities": capabilities,
    }
    if unknown:
        value["_unknown"] = unknown
    return ValidationResult(True, (), value)
