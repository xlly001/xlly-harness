# -*- coding: utf-8 -*-
"""工具入参 schema：从函数签名生成、校验，并导出为 OpenAPI 片段。

边界（先把不能做的写清楚，避免后来者误读）
------------------------------------------
1. 只读**函数签名**（``inspect`` + ``typing.get_type_hints(include_extras=True)``）。
   签名里没有的信息一律不猜：参数的自然语言说明仍以注册表里手写的
   ``@tool(..., params=...)`` 为准，本模块不覆盖、不合成描述。
2. 生成物是 JSON Schema 片段（OpenAPI 3.0/3.1 的 ``schema`` 对象都能吃）：
   ``type`` / ``required`` / ``default`` / ``enum`` / ``minimum`` /
   ``maximum`` / ``items`` / ``properties`` / ``additionalProperties``。
   映射不到 JSON 类型的注解，如实写成 ``{"unsupported": "<稳定名>"}``，
   **不**降级成 ``string`` 蒙混过去。
3. ``validate(args, schema)`` **不抛异常**：一次返回全部错误；每条含
   ``path`` 与 ``message``，另附 ``code`` / ``params`` 供调用方自行渲染。
   校验器自身出错也只落到一条 ``validator_error``，不穿透给调用方。
4. 确定性：同一函数两次生成，``canonical_json`` 逐字节相同（测试钉住）。
   不写 ``repr()``、不写内存地址、不依赖字典插入顺序表达语义。
5. 用户可见文本全部走 i18n key（``tool_schema.err.*``）。本模块只交词条块，
   不改 ``i18n.py`` / ``i18n_data/*``；词条合并前 ``message`` 回落成稳定的
   key 字符串，**不会**出现写死的中文/英文句子。
6. 纯标准库、零第三方依赖；四端可跑（本机只在 Windows 实跑，其余未验证）。
"""
from __future__ import annotations

import enum
import inspect
import json
import re
import typing

from collections import abc as _abc

__all__ = [
    "Range",
    "build",
    "build_parameters",
    "build_tool_schema",
    "canonical_json",
    "export_openapi_fragment",
    "validate",
]

#: ``X | Y`` 的 origin（3.10+ 才有 ``types.UnionType``；3.9 上退化为空 tuple）。
try:                                                            # pragma: no cover
    import types as _types
    _UNION_ORIGINS = (typing.Union, _types.UnionType)
except AttributeError:                                          # pragma: no cover
    _UNION_ORIGINS = (typing.Union,)

#: 能映射成 JSON 数组的容器原始类型。
_ARRAY_ORIGINS = (list, tuple, set, frozenset)

#: 递归下钻上限：防止自引用注解把生成器打成无限递归。
_MAX_DEPTH = 6


class Range:
    """数值范围标记，配合 ``typing.Annotated`` 使用。

    ``Annotated[int, Range(1, 10)]`` 会生成 ``minimum: 1`` / ``maximum: 10``。
    只处理**数值**边界；字符串长度、数组长度不在本类职责内（不做猜测）。
    """

    __slots__ = ("minimum", "maximum", "exclusive_minimum", "exclusive_maximum")

    def __init__(self, minimum=None, maximum=None,
                 exclusive_minimum=False, exclusive_maximum=False):
        self.minimum = minimum
        self.maximum = maximum
        self.exclusive_minimum = bool(exclusive_minimum)
        self.exclusive_maximum = bool(exclusive_maximum)

    def as_schema(self):
        """转成 JSON Schema 的边界键；未声明的一侧不出现。"""
        out = {}
        if self.minimum is not None:
            key = "exclusiveMinimum" if self.exclusive_minimum else "minimum"
            out[key] = self.minimum
        if self.maximum is not None:
            key = "exclusiveMaximum" if self.exclusive_maximum else "maximum"
            out[key] = self.maximum
        return out

    def __repr__(self):
        return "Range(minimum=%r, maximum=%r)" % (self.minimum, self.maximum)


# ── 类型注解 -> JSON Schema ────────────────────────────────────
def _stable_name(tp):
    """注解的稳定名字：只用模块名 + qualname，绝不拼 ``repr``（可能带地址）。"""
    if tp is None or tp is type(None):
        return "null"
    if isinstance(tp, str):
        return "forward_ref:" + tp
    mod = getattr(tp, "__module__", "") or ""
    qual = getattr(tp, "__qualname__", None) or getattr(tp, "__name__", None)
    if qual:
        return qual if not mod or mod == "builtins" else mod + "." + qual
    return str(tp)


def _literal_schema(values):
    """``Literal[...]`` / ``Enum`` 的候选值 -> enum 片段；非 JSON 标量如实标注。"""
    if not values:
        return {"unsupported": "empty_literal"}
    for item in values:
        if isinstance(item, enum.Enum):
            item = item.value
        if isinstance(item, bool) or not isinstance(item, (str, int, float)):
            return {"unsupported": "literal_not_json", "values": [str(v) for v in values]}
    plain = [v.value if isinstance(v, enum.Enum) else v for v in values]
    frag = {"enum": plain}
    kind = _common_kind(plain)
    if kind:
        frag["type"] = kind
    return frag


def _common_kind(values):
    """一组标量的统一 JSON 类型；混合类型返回空串（不猜一个）。"""
    kinds = set()
    for value in values:
        if isinstance(value, bool):
            kinds.add("boolean")
        elif isinstance(value, int):
            kinds.add("integer")
        elif isinstance(value, float):
            kinds.add("number")
        elif isinstance(value, str):
            kinds.add("string")
        else:
            return ""
    if len(kinds) == 1:
        return kinds.pop()
    return ""


def _array_schema(seq, args, depth):
    """list/tuple/set/frozenset 的数组片段。"""
    frag = {"type": "array"}
    if seq in (set, frozenset):
        frag["uniqueItems"] = True
    if not args:
        return frag
    if seq is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            frag["items"] = _schema_for(args[0], depth + 1)
            return frag
        if len(args) != 1:
            # 异构定长元组在 JSON 数组里没有对应写法，不硬塞。
            return {"unsupported": "tuple_heterogeneous",
                    "items": [_stable_name(a) for a in args]}
        frag["items"] = _schema_for(args[0], depth + 1)
        return frag
    if len(args) >= 1:
        frag["items"] = _schema_for(args[0], depth + 1)
    return frag


def _mapping_schema(args, depth):
    """dict / Mapping 的对象片段；键不是字符串时如实标注键类型。"""
    frag = {"type": "object"}
    if not args:
        return frag
    if len(args) >= 2:
        key_tp, val_tp = args[0], args[1]
        frag["additionalProperties"] = _schema_for(val_tp, depth + 1)
        if key_tp is not str:
            frag["x-key-type"] = _stable_name(key_tp)
    return frag


def _schema_for(tp, depth=0):
    """单个注解 -> JSON Schema 片段（幂等、无副作用）。"""
    if depth > _MAX_DEPTH:
        return {"unsupported": "depth_limit"}
    if tp is inspect.Parameter.empty or tp is typing.Any:
        return {}
    meta = getattr(tp, "__metadata__", None)
    if meta is not None and hasattr(tp, "__origin__"):
        frag = _schema_for(tp.__origin__, depth + 1)
        frag = dict(frag)
        for item in meta:
            if isinstance(item, Range):
                frag.update(item.as_schema())
        return frag
    if tp is None or tp is type(None):
        return {"type": "null"}
    if isinstance(tp, str):
        return {"unsupported": _stable_name(tp)}
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if origin in _UNION_ORIGINS:
        non_null = [a for a in args if a is not type(None)]
        if len(non_null) == 1 and len(args) == 2:
            frag = dict(_schema_for(non_null[0], depth + 1))
            frag["nullable"] = True
            return frag
        return {"unsupported": "union",
                "options": [_stable_name(a) for a in args]}
    if origin is typing.Literal:
        return _literal_schema(list(args))
    if isinstance(tp, type) and issubclass(tp, enum.Enum):
        return _literal_schema(list(tp))
    seq = origin if origin is not None else tp
    if seq in _ARRAY_ORIGINS:
        return _array_schema(seq, args, depth)
    if seq is dict:
        return _mapping_schema(args, depth)
    if seq is _abc.Mapping:
        return _mapping_schema(args, depth)
    if seq in (_abc.Sequence, _abc.MutableSequence):
        return _array_schema(list, args, depth)
    if seq in (_abc.Set, _abc.MutableSet):
        return _array_schema(set, args, depth)
    if tp is bool:
        return {"type": "boolean"}
    if tp is int:
        return {"type": "integer"}
    if tp is float:
        return {"type": "number"}
    if tp is str:
        return {"type": "string"}
    if tp in (bytes, bytearray):
        return {"unsupported": "bytes"}
    return {"unsupported": _stable_name(tp)}


# ── 签名 -> 参数 schema ────────────────────────────────────────
def _type_hints(fn):
    """解析注解（含字符串注解与 ``Annotated``）；失败时退回原始注解。"""
    try:
        return typing.get_type_hints(fn, include_extras=True)
    except Exception:                                          # noqa: BLE001
        return {}


def _json_default(value):
    """JSON 可表达的默认值 -> (True, 值)；否则 (False, None)，不猜替代物。"""
    if isinstance(value, enum.Enum):
        value = value.value
    try:
        text = json.dumps(value, ensure_ascii=False, allow_nan=False)
        return True, json.loads(text)
    except (TypeError, ValueError):
        return False, None


def build_parameters(fn):
    """从函数签名生成 ``parameters`` 对象（``type: object``）。"""
    sig = inspect.signature(fn)
    hints = _type_hints(fn)
    props, required = {}, []
    for name, param in sig.parameters.items():
        if name in ("self", "cls"):
            continue
        kind = param.kind
        if kind in (inspect.Parameter.VAR_POSITIONAL,
                    inspect.Parameter.VAR_KEYWORD):
            props[name] = {"unsupported": "varargs:" + name}
            continue
        annotation = hints.get(name, param.annotation)
        frag = dict(_schema_for(annotation))
        if (param.default is None and isinstance(frag.get("type"), str)
                and not frag.get("nullable")):
            # ``x: list = None`` 这类写法：默认值本身就是 null，若 schema 不认
            # null，连它自己声明的默认值都过不了校验。这里只补 nullable，
            # 不替注解改类型。
            frag["nullable"] = True
        if param.default is not inspect.Parameter.empty:
            ok, value = _json_default(param.default)
            if ok:
                frag["default"] = value
            elif "unsupported" not in frag:
                frag["x-default-unsupported"] = _stable_name(type(param.default))
        props[name] = frag
        if param.default is inspect.Parameter.empty:
            required.append(name)
    return {"type": "object", "properties": props, "required": required}


def build_tool_schema(fn, name=None, description=None):
    """生成 OpenAI 工具格式的 schema（``type: function``）。

    描述缺省取 docstring 第一行（与注册表 ``_bare_tool`` 的口径一致）；
    显式传入 ``name`` / ``description`` 时以调用方为准。
    """
    if not callable(fn):
        raise TypeError("build_tool_schema 需要可调用对象，收到 %s"
                        % type(fn).__name__)
    tool_name = str(name or getattr(fn, "__name__", "tool") or "tool")
    desc = description
    if desc is None:
        doc = (inspect.getdoc(fn) or "").strip()
        desc = doc.splitlines()[0].strip() if doc else ""
    return {"type": "function", "function": {
        "name": tool_name,
        "description": str(desc or ""),
        "parameters": build_parameters(fn),
    }}


def canonical_json(obj):
    """确定性 JSON 文本：键排序、紧凑分隔、禁止 NaN/Infinity。"""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


# ── 按名字取 schema（路由与文档共用的入口） ────────────────────
def _registry():
    """延迟导入注册表：避免 core 在启动期就拉起整个 tools 包。"""
    from ..tools import registry as _reg
    return _reg


def _inner_schema(fn):
    """注册表里的 ``function`` 片段 -> 补齐 properties/required 的副本。"""
    params = fn.get("parameters")
    if not isinstance(params, dict):
        params = {"type": "object", "properties": {}, "required": []}
    params = dict(params)
    if not isinstance(params.get("properties"), dict):
        params["properties"] = {}
    if not isinstance(params.get("required"), list):
        params["required"] = []
    out = {"name": fn.get("name"),
           "description": str(fn.get("description") or ""),
           "parameters": params}
    if "x-timeout-seconds" in fn:
        out["x-timeout-seconds"] = fn["x-timeout-seconds"]
    return out


def build(name, tools=None, functions=None):
    """按工具名取 schema，返回 ``(real_name, schema, source)``。

    ``source`` ∈ ``{"registry", "signature", ""}``：注册表里声明过的走
    ``registry``；只注册了实现、没声明 schema 的，退回签名生成并标
    ``signature``；两者都没有则返回 ``(None, None, "")``。

    ``tools`` / ``functions`` 可注入（默认读 ``tools.registry.TOOLS`` /
    ``TOOL_MAP``），路由层、文档生成器与测试因此共用同一份 schema，不必
    各抄一套参数定义。
    """
    wanted = str(name or "")
    if not wanted:
        return None, None, ""
    reg = None
    if tools is None or functions is None:
        try:
            reg = _registry()
        except Exception:                                      # noqa: BLE001
            reg = None
    aliases = getattr(reg, "TOOL_ALIASES", {}) if reg is not None else {}
    real = aliases.get(wanted, wanted) if isinstance(aliases, dict) else wanted
    if tools is None:
        tools = getattr(reg, "TOOLS", []) if reg is not None else []
    if functions is None:
        functions = getattr(reg, "TOOL_MAP", {}) if reg is not None else {}
    for item in tools or []:
        fn = item.get("function") if isinstance(item, dict) else None
        if isinstance(fn, dict) and fn.get("name") == real:
            return real, _inner_schema(fn), "registry"
    fn_obj = (functions or {}).get(real)
    if callable(fn_obj):
        schema = build_tool_schema(fn_obj, name=real)["function"]
        return real, schema, "signature"
    return None, None, ""


# ── 校验（一次返回全部错误，不抛） ────────────────────────────
def _leaf(path):
    """路径末段的名字（``$.items[2].name`` -> ``name``）。"""
    text = str(path or "")
    if "[" in text:
        text = text[:text.rindex("[")]
    if "." in text:
        return text.rsplit(".", 1)[1]
    return text


def _join(path, name):
    return ("%s.%s" % (path, name)) if path and path != "$" else "$." + str(name)


def _actual_name(value):
    """Python 值 -> JSON 词汇里的类型名（给提示词用，不给 Python 类名）。"""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, (list, tuple)):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _type_label(expected):
    return ",".join(str(x) for x in expected) if isinstance(expected, list) else str(expected)


def _type_ok(value, expected):
    """单个 JSON 类型判据；``expected`` 可以是数组（联合类型）。"""
    if isinstance(expected, list):
        return any(_type_ok(value, one) for one in expected)
    if expected == "integer":
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return True
        return isinstance(value, float) and value.is_integer()
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, (list, tuple))
    if expected == "object":
        return isinstance(value, dict)
    if expected == "null":
        return value is None
    return True


def _message(code, translator, params):
    """i18n 文案；词条未合并时回落为稳定 key（不写死任何自然语言）。"""
    key = "tool_schema.err." + code
    fn = translator
    if fn is None:
        try:
            from ..i18n import t as fn  # 延迟导入：避免 core 启动即拉 i18n
        except Exception:                                      # noqa: BLE001
            return key
    try:
        text = fn(key, **params)
    except Exception:                                          # noqa: BLE001
        return key
    return text or key


def _error(path, code, translator, **params):
    return {"path": path, "code": code, "params": params,
            "message": _message(code, translator, params)}


def _check_bounds(value, spec, path, translator, errors):
    """数值边界（``exclusive*`` 只认数字写法；布尔旧写法忽略，不猜语义）。"""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return
    rules = (
        ("minimum", lambda v, b: v < b, "minimum"),
        ("exclusiveMinimum", lambda v, b: v <= b, "exclusive_minimum"),
        ("maximum", lambda v, b: v > b, "maximum"),
        ("exclusiveMaximum", lambda v, b: v >= b, "exclusive_maximum"),
    )
    for key, bad, code in rules:
        bound = spec.get(key)
        if isinstance(bound, bool) or not isinstance(bound, (int, float)):
            continue
        if bad(value, bound):
            errors.append(_error(path, code, translator,
                                 name=_leaf(path), value=bound))


def _check_object(value, spec, path, translator, errors):
    """对象：必填、已知属性、``additionalProperties``。"""
    props = spec.get("properties")
    props = props if isinstance(props, dict) else {}
    required = spec.get("required")
    required = required if isinstance(required, list) else []
    for name in sorted((str(x) for x in required)):
        if name not in value:
            errors.append(_error(_join(path, name), "required", translator,
                                 name=name))
    for name, item in props.items():
        if name in value:
            _check_value(value[name], item, _join(path, name), translator, errors)
    extra = spec.get("additionalProperties")
    for name in sorted(value):
        if name in props:
            continue
        if extra is False:
            errors.append(_error(_join(path, name), "additional_not_allowed",
                                 translator, name=str(name)))
        elif isinstance(extra, dict):
            _check_value(value[name], extra, _join(path, name), translator, errors)


def _check_value(value, spec, path, translator, errors):
    """单个值：类型 -> 枚举 -> 边界 -> 递归子结构。"""
    if not isinstance(spec, dict) or "unsupported" in spec:
        return
    if value is None:
        if spec.get("nullable") or spec.get("type") == "null":
            return
        errors.append(_error(path, "null_not_allowed", translator,
                             name=_leaf(path)))
        return
    expected = spec.get("type")
    if expected and not _type_ok(value, expected):
        errors.append(_error(path, "type", translator, name=_leaf(path),
                             expected=_type_label(expected),
                             actual=_actual_name(value)))
        return
    choices = spec.get("enum")
    if isinstance(choices, list) and choices and value not in choices:
        errors.append(_error(path, "enum", translator, name=_leaf(path),
                             expected=", ".join(str(x) for x in choices[:8]),
                             actual=str(value)))
        return
    _check_bounds(value, spec, path, translator, errors)
    items = spec.get("items")
    if isinstance(value, (list, tuple)) and isinstance(items, dict):
        for index, item in enumerate(value):
            _check_value(item, items, "%s[%d]" % (path, index),
                         translator, errors)
    if isinstance(value, dict):
        _check_object(value, spec, path, translator, errors)


def _parameters_of(schema):
    """把三种常见入参规范成 ``parameters`` 对象。

    支持：``{"type":"function","function":{...}}`` / ``{"parameters":{...}}`` /
    直接的 ``{"type":"object","properties":{...}}``。
    """
    if not isinstance(schema, dict):
        return None
    inner = schema.get("function")
    if isinstance(inner, dict):
        return inner.get("parameters")
    params = schema.get("parameters")
    if isinstance(params, dict):
        return params
    return schema


def validate(args, schema, translator=None):
    """按 schema 校验参数，返回错误列表；**任何情况下都不抛异常**。

    每条形如 ``{"path": "$.offset", "message": "...", "code": "...",
    "params": {...}}``。``translator`` 可注入 ``(key, **kwargs) -> str``；
    缺省走 ``xlly_harness.i18n.t``，词条未合并时 ``message`` 为 key 本身。
    """
    errors = []
    try:
        if not isinstance(args, dict):
            return [_error("$", "args_not_object", translator,
                           actual=_actual_name(args))]
        spec = _parameters_of(schema)
        if not isinstance(spec, dict):
            return [_error("$", "schema_invalid", translator)]
        _check_object(args, spec, "$", translator, errors)
    except Exception as exc:                                   # noqa: BLE001
        errors.append(_error("$", "validator_error", translator,
                             detail=type(exc).__name__))
    return errors


# ── OpenAPI 片段 ──────────────────────────────────────────────
def _looks_like_tool(item):
    return isinstance(item, dict) and (
        "function" in item or "parameters" in item or "name" in item)


def _iter_specs(tools):
    """把入参摊平成条目列表：单个工具 / 工具列表 / ``{名字: 工具}`` 映射。"""
    if tools is None:
        return []
    if callable(tools) or _looks_like_tool(tools):
        return [tools]
    if isinstance(tools, dict):
        return list(tools.values())
    try:
        return list(tools)
    except TypeError:
        return [tools]


def _normalize_tool(item):
    """(name, description, parameters)；callable 走签名生成。"""
    if callable(item):
        fn = build_tool_schema(item)["function"]
        return fn["name"], fn["description"], fn["parameters"]
    if isinstance(item, dict) and isinstance(item.get("function"), dict):
        item = item["function"]
    if not isinstance(item, dict):
        raise TypeError("无法识别的工具条目：%s" % type(item).__name__)
    name = str(item.get("name") or "tool")
    desc = str(item.get("description") or "")
    params = item.get("parameters")
    if not isinstance(params, dict):
        params = {"type": "object", "properties": {}}
    return name, desc, params


def _component_name(name, used):
    """OpenAPI 组件名（只允许 ``[A-Za-z0-9._-]``），重名按出现序加后缀。"""
    raw = re.sub(r"[^0-9A-Za-z._-]", "_", str(name or "")) or "tool"
    base = "ToolArgs_" + raw
    count = used.get(base, 0) + 1
    used[base] = count
    return base if count == 1 else "%s__%d" % (base, count)


def export_openapi_fragment(tools):
    """把工具 schema 导出成可直接并进 OpenAPI 文档的片段。

    返回 ``{"components": {"schemas": {...}}, "x-xlly-tool-index": [...]}``。
    路由层与模型工具列表都引用同一份 ``#/components/schemas/ToolArgs_<name>``，
    不再各抄一份参数定义。条目按工具名排序，重复调用逐字节相同。
    """
    rows = [_normalize_tool(item) for item in _iter_specs(tools)]
    rows.sort(key=lambda row: (row[0], row[1]))
    schemas, index, used = {}, [], {}
    for name, desc, params in rows:
        comp = _component_name(name, used)
        body = json.loads(json.dumps(params, ensure_ascii=False))
        body.setdefault("title", name)
        schemas[comp] = body
        index.append({"name": name, "description": desc,
                      "request_schema": "#/components/schemas/" + comp})
    return {"components": {"schemas": schemas}, "x-xlly-tool-index": index}
