# -*- coding: utf-8 -*-
"""tool_schema：签名生成 / 校验 / OpenAPI 导出 / 确定性。

隔离约定：本套件强制把 ``XLLY_DATA`` 指向私有临时根，并在退出时显式清理，
不依赖全局数据根，也不留 ``xlly_*`` 临时目录（与项目既有测试纪律一致）。
"""
import json
import os
import shutil
import sys
import tempfile
import typing

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _testpath  # noqa: E402,F401  （统一把子仓根塞进 sys.path）

_TMP = tempfile.mkdtemp(prefix="xlly_tool_schema_")
os.environ["XLLY_DATA"] = _TMP          # 强制赋值，不用 setdefault

from xlly_harness.core import tool_schema as TS  # noqa: E402

_FAILED = []
_CHECKS = [0]


def check(name, cond, detail=""):
    """与套件既有风格一致：累计检查数，失败只记录不中断。"""
    _CHECKS[0] += 1
    if cond:
        return True
    _FAILED.append("%s | %s" % (name, detail))
    sys.stderr.write("FAIL %s | %s\n" % (name, detail))
    return False


# ── 被检查的样例函数（覆盖类型 / 必填 / 默认值 / 枚举 / 范围） ──
def _sample(path: str, offset: int = 0, limit: int = 2000,
            tags: typing.Optional[typing.List[str]] = None,
            verbose: bool = False):
    """Read a text file."""
    return None


_MODE = typing.Literal["fast", "safe"]


def _ranged(mode: _MODE, level: typing.Annotated[int, TS.Range(1, 10, True, False)] = 3):
    """Enum and range sample."""
    return None


class _Weird(object):
    pass


def _unsupported(x: _Weird, y: bytes):
    """Unsupported sample."""
    return None


# ── 1. 类型 / 必填 / 默认值 ──────────────────────────────────
def test_signature_types():
    params = TS.build_parameters(_sample)
    props = params["properties"]
    check("object type", params["type"] == "object", params.get("type"))
    check("path type", props["path"] == {"type": "string"}, props["path"])
    check("offset type", props["offset"]["type"] == "integer", props["offset"])
    check("offset default", props["offset"]["default"] == 0, props["offset"])
    check("limit default", props["limit"]["default"] == 2000, props["limit"])
    check("tags items", props["tags"]["items"] == {"type": "string"}, props["tags"])
    check("tags nullable", props["tags"].get("nullable") is True, props["tags"])
    check("required only path", params["required"] == ["path"], params["required"])
    check("bool type", props["verbose"]["type"] == "boolean", props["verbose"])


# ── 2. 枚举 / 范围 ──────────────────────────────────────────
def test_enum_and_range():
    props = TS.build_parameters(_ranged)["properties"]
    check("literal enum", props["mode"].get("enum") == ["fast", "safe"], props["mode"])
    check("literal type", props["mode"].get("type") == "string", props["mode"])
    check("range exclusive min", props["level"].get("exclusiveMinimum") == 1, props["level"])
    check("range max", props["level"].get("maximum") == 10, props["level"])
    check("range default", props["level"].get("default") == 3, props["level"])


# ── 3. 抽象容器（Mapping / Sequence / Set） ────────────────
def _abstract(mapping: typing.Mapping[str, int],
              seq: typing.Sequence[float],
              bag: typing.Set[str]):
    """Abstract containers."""
    return None


def test_abstract_containers():
    props = TS.build_parameters(_abstract)["properties"]
    check("mapping object", props["mapping"]["type"] == "object", props["mapping"])
    check("mapping values",
          props["mapping"]["additionalProperties"] == {"type": "integer"},
          props["mapping"])
    check("sequence array", props["seq"]["items"] == {"type": "number"}, props["seq"])
    check("set unique", props["bag"].get("uniqueItems") is True, props["bag"])


# ── 4. 不支持的类型必须如实标注 ────────────────────────────
def test_unsupported_annotations():
    props = TS.build_parameters(_unsupported)["properties"]
    check("unknown class unsupported", "unsupported" in props["x"], props["x"])
    check("unknown class named", "_Weird" in str(props["x"].get("unsupported")), props["x"])
    check("no guessed string", "type" not in props["x"], props["x"])
    check("bytes unsupported", props["y"].get("unsupported") == "bytes", props["y"])
    check("unsupported still listed", "x" in props, sorted(props))


# ── 4. 校验：一次返回全部错误，绝不抛异常 ──────────────────
_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "mode": {"type": "string", "enum": ["fast", "safe"]},
        "level": {"type": "integer", "minimum": 1, "maximum": 5},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["name", "mode"],
    "additionalProperties": False,
}

_BAD = {"mode": "turbo", "level": 9, "tags": ["ok", 3], "extra": 1}


def test_validate_collects_all():
    errors = TS.validate(_BAD, _SCHEMA)
    codes = sorted(e["code"] for e in errors)
    paths = sorted(e["path"] for e in errors)
    check("error count", len(errors) == 5, codes)
    check("codes", codes == ["additional_not_allowed", "enum", "maximum",
                             "required", "type"], codes)
    check("paths", paths == ["$.extra", "$.level", "$.mode", "$.name",
                             "$.tags[1]"], paths)
    check("message present", all(e.get("message") for e in errors), errors)


def test_validate_never_raises():
    for name, call in (
        ("none schema", lambda: TS.validate({}, None)),
        ("non-dict args", lambda: TS.validate(None, _SCHEMA)),
        ("bad property spec", lambda: TS.validate({"x": 1}, {"properties": {"x": "boom"}})),
        ("unsupported skip", lambda: TS.validate({"x": object()},
                                                 {"properties": {"x": {"unsupported": "bytes"}}})),
        ("non-dict schema", lambda: TS.validate({}, "nope")),
    ):
        try:
            out = call()
            check(name + " returns list", isinstance(out, list), type(out))
        except Exception as exc:                               # noqa: BLE001
            check(name + " must not raise", False, repr(exc))
    check("schema invalid code", TS.validate({}, None)[0]["code"] == "schema_invalid")
    check("args not object code", TS.validate(None, _SCHEMA)[0]["code"] == "args_not_object")
    check("unsupported skip empty", TS.validate(
        {"x": object()}, {"properties": {"x": {"unsupported": "bytes"}}}) == [])


def test_validate_translator():
    errors = TS.validate(_BAD, _SCHEMA, translator=lambda key, **kw: "T:" + key)
    check("translator used", all(e["message"].startswith("T:tool_schema.err.") for e in errors),
          [e["message"] for e in errors])
    plain = TS.validate(_BAD, _SCHEMA)
    check("default message is key", plain[0]["message"].startswith("tool_schema.err."),
          plain[0]["message"])


# ── 5. 生成 -> 校验闭环 ────────────────────────────────────
def test_generated_roundtrip():
    schema = TS.build_tool_schema(_sample)["function"]["parameters"]
    ok = TS.validate({"path": "a.txt", "offset": 10, "tags": ["x"]}, schema)
    check("valid args pass", ok == [], ok)
    bad = TS.validate({"path": "a.txt", "offset": "x"}, schema)
    check("type error caught", [e["path"] for e in bad] == ["$.offset"], bad)
    missing = TS.validate({}, schema)
    check("required caught", [e["path"] for e in missing] == ["$.path"], missing)


# ── 6. 确定性：两次生成逐字节相同 ──────────────────────────
def test_determinism():
    first = TS.canonical_json(TS.build_tool_schema(_sample))
    for _ in range(4):
        again = TS.canonical_json(TS.build_tool_schema(_sample))
        check("schema byte-identical", first == again,
              first[:80] + " != " + again[:80])
    check("no memory address", "0x" not in first, first[:120])


# ── 7. OpenAPI 片段 ────────────────────────────────────────
def test_openapi_fragment():
    tools = [TS.build_tool_schema(_sample), _sample,
             {"name": "plain", "description": "plain tool",
              "parameters": {"type": "object", "properties": {}}}]
    frag = TS.export_openapi_fragment(tools)
    schemas = frag["components"]["schemas"]
    names = [row["name"] for row in frag["x-xlly-tool-index"]]
    check("sorted names", names == sorted(names), names)
    check("callable accepted", "ToolArgs__sample" in schemas, sorted(schemas))
    check("collision suffixed", "ToolArgs__sample__2" in schemas, sorted(schemas))
    check("plain present", "ToolArgs_plain" in schemas, sorted(schemas))
    for row in frag["x-xlly-tool-index"]:
        ref = row["request_schema"].rsplit("/", 1)[-1]
        check("ref resolves", ref in schemas, ref)
    check("title added", schemas["ToolArgs_plain"].get("title") == "plain",
          schemas["ToolArgs_plain"])
    text = json.dumps(frag, ensure_ascii=False)
    check("json serializable", bool(text), text[:40])
    again = TS.canonical_json(TS.export_openapi_fragment(tools))
    check("fragment byte-identical", TS.canonical_json(frag) == again)


# ── 8. 与注册表共用同一份 schema ──────────────────────────
def test_registry_shared_schema():
    from xlly_harness.tools import files as _files  # noqa: F401  注册 read_file 等
    from xlly_harness.tools import registry as reg
    if "read_file" not in reg.TOOL_MAP:
        check("registry has read_file", False, sorted(reg.TOOL_MAP)[:5])
        return
    frag = TS.export_openapi_fragment(reg.TOOLS)
    schemas = frag["components"]["schemas"]
    check("registry component", "ToolArgs_read_file" in schemas, sorted(schemas)[:5])
    declared = None
    for item in reg.TOOLS:
        fn = item.get("function") if isinstance(item, dict) else None
        if isinstance(fn, dict) and fn.get("name") == "read_file":
            declared = fn.get("parameters")
            break
    check("declared schema found", isinstance(declared, dict), declared)
    got = dict(schemas["ToolArgs_read_file"])
    got.pop("title", None)
    check("same parameters object", got == declared,
          "%s != %s" % (got, declared))


def test_build_by_name():
    from xlly_harness.tools import files as _files  # noqa: F401  注册 read_file 等
    real, schema, source = TS.build("read_file")
    check("build real name", real == "read_file", real)
    check("build source registry", source == "registry", source)
    check("build has params", isinstance(schema.get("parameters"), dict), schema)
    check("build description", isinstance(schema.get("description"), str), schema)
    check("build unknown", TS.build("__no_such_tool__") == (None, None, ""),
          TS.build("__no_such_tool__"))
    fallback = TS.build("ghost", tools=[], functions={"ghost": _sample})
    check("build signature fallback", fallback[2] == "signature", fallback[2])
    check("build signature name", fallback[1]["name"] == "ghost", fallback[1])
    check("build signature params",
          fallback[1]["parameters"]["properties"]["path"] == {"type": "string"},
          fallback[1])


def main():
    test_signature_types()
    test_enum_and_range()
    test_abstract_containers()
    test_unsupported_annotations()
    test_validate_collects_all()
    test_validate_never_raises()
    test_validate_translator()
    test_generated_roundtrip()
    test_determinism()
    test_openapi_fragment()
    test_registry_shared_schema()
    test_build_by_name()


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
    if _FAILED:
        sys.stderr.write("tool_schema_test: %d checks, %d failed\n"
                         % (_CHECKS[0], len(_FAILED)))
        for item in _FAILED:
            sys.stderr.write("  - %s\n" % item)
        sys.exit(1)
    print("tool_schema_test: %d checks, 0 failed" % _CHECKS[0])
