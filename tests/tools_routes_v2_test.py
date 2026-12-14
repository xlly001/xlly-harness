"""routes_tools_v2 自测：schema 摘要 / 详情 / 全量校验 / 调用 / OpenAPI 片段。

依赖隔离：XLLY_DATA 指向临时目录，测试结束删除；探测工具在 tearDownModule 注销，
避免污染同进程的其它套件。待登记进 tests/run_quick.py 的 QUICK 清单。
"""
import os
import shutil
import string
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

_DATA = tempfile.mkdtemp(prefix="xlly-tools-v2-")
os.environ["XLLY_DATA"] = _DATA

from xlly_harness.server import routes_tools_v2 as R  # noqa: E402
from xlly_harness.tools import registry  # noqa: E402
from xlly_harness.tools.registry import execute, result_ok  # noqa: E402

_PROBES = ("v2_probe_echo", "v2_probe_pair", "v2_probe_counter")
_CALLS = {"v2_probe_counter": 0}


def _probe_echo(text):
    """Echo text back."""
    return "echo:" + str(text)


def _probe_pair(alpha, beta):
    """Pair probe."""
    return "%s|%s" % (alpha, beta)


def _probe_counter(text):
    """Count invocations."""
    _CALLS["v2_probe_counter"] += 1
    return "count:" + str(text)


def setUpModule():
    registry.tool("v2_probe_echo", "Echo text back",
                  {"text": {"type": "string"}}, ["text"])(_probe_echo)
    registry.tool("v2_probe_pair", "Pair probe",
                  {"alpha": {"type": "string"},
                   "beta": {"type": "integer"}}, ["alpha", "beta"])(_probe_pair)
    registry.tool("v2_probe_counter", "Count invocations",
                  {"text": {"type": "string"}}, ["text"])(_probe_counter)


def tearDownModule():
    try:
        registry.remove_tools(list(_PROBES))
    except Exception:                                       # noqa: BLE001
        pass
    shutil.rmtree(_DATA, ignore_errors=True)


class ToolRoutesV2Test(unittest.TestCase):
    def test_list_contains_probe_and_schema_summary(self):
        body, code = R.list_tools({"scope": ["all"]})
        self.assertEqual(code, 200, body)
        self.assertTrue(body["ok"])
        names = {item["name"] for item in body["tools"]}
        self.assertIn("v2_probe_pair", names)
        item = next(x for x in body["tools"] if x["name"] == "v2_probe_pair")
        self.assertEqual(item["parameter_count"], 2)
        self.assertEqual(item["required"], ["alpha", "beta"])
        self.assertEqual(item["source"], "registry")
        for key in ("name", "title", "description", "source", "core", "aliases"):
            self.assertIn(key, item)

    def test_list_rejects_unknown_scope_structured(self):
        body, code = R.list_tools({"scope": ["nope"]})
        self.assertEqual(code, 400)
        self.assertFalse(body["ok"])
        self.assertEqual(body["errors"][0]["path"], "$.scope")
        self.assertEqual(body["errors"][0]["code"], "enum")

    def test_detail_returns_full_schema(self):
        body, code = R.tool_detail("v2_probe_pair")
        self.assertEqual(code, 200, body)
        tool = body["tool"]
        self.assertEqual(tool["resolved_name"], "v2_probe_pair")
        self.assertEqual(tool["parameters"]["type"], "object")
        self.assertEqual(sorted(tool["parameters"]["properties"]), ["alpha", "beta"])
        self.assertEqual(tool["parameters"]["required"], ["alpha", "beta"])
        self.assertEqual(tool["call_schema"]["required"], ["name", "args"])
        self.assertFalse(tool["call_schema"]["additionalProperties"])

    def test_detail_unknown_tool_is_404(self):
        body, code = R.tool_detail("v2_probe_missing")
        self.assertEqual(code, 404)
        self.assertEqual(body["errors"][0]["code"], "unknown_tool")

    def test_validate_collects_all_errors_not_just_first(self):
        body, code = R.validate_tool({
            "name": "v2_probe_pair",
            "args": {"alpha": 7, "beta": "not-a-number"},
        })
        self.assertEqual(code, 400)
        self.assertEqual(body["error_count"], 2)
        self.assertEqual([e["path"] for e in body["errors"]], ["$.alpha", "$.beta"])
        self.assertEqual([e["code"] for e in body["errors"]], ["type", "type"])
        self.assertTrue(all(e["message"] for e in body["errors"]))

    def test_validate_reports_every_required_field(self):
        body, code = R.validate_tool({"name": "v2_probe_pair", "args": {}})
        self.assertEqual(code, 400)
        self.assertEqual([e["path"] for e in body["errors"]],
                         ["$.alpha", "$.beta"])
        self.assertTrue(all(e["code"] == "required" for e in body["errors"]))

    def test_validate_ok(self):
        body, code = R.validate_tool({
            "name": "v2_probe_pair",
            "args": {"alpha": "x", "beta": 3},
        })
        self.assertEqual(code, 200, body)
        self.assertTrue(body["ok"])
        self.assertEqual(body["errors"], [])

    def test_validate_args_not_object_is_structured(self):
        body, code = R.validate_tool({"name": "v2_probe_echo", "args": []})
        self.assertEqual(code, 400)
        self.assertEqual(body["errors"][0]["path"], "$.args")
        self.assertEqual(body["errors"][0]["code"], "type")

    def test_call_refuses_invalid_args_without_executing(self):
        _CALLS["v2_probe_counter"] = 0
        body, code = R.call_tool({"name": "v2_probe_counter", "args": {}})
        self.assertEqual(code, 400)
        self.assertEqual(body["error_count"], 1)
        self.assertEqual(_CALLS["v2_probe_counter"], 0)

    def test_call_executes_after_validation(self):
        from xlly_harness.safety import permission
        permission.mark_approved()
        try:
            body, code = R.call_tool({
                "name": "v2_probe_echo", "args": {"text": "hi"},
            })
        finally:
            permission.clear_approved()
        self.assertEqual(code, 200, body)
        self.assertTrue(body["ok"])
        self.assertEqual(body["result"], "echo:hi")
        self.assertIsInstance(body["elapsed_ms"], int)

    def test_call_unknown_tool_is_404(self):
        body, code = R.call_tool({"name": "v2_probe_missing", "args": {}})
        self.assertEqual(code, 404)
        self.assertEqual(body["errors"][0]["code"], "unknown_tool")

    def test_openapi_fragment_is_complete(self):
        frag = R.export_openapi_fragment()
        self.assertEqual(frag["openapi"], R.OPENAPI_VERSION)
        for key in ("info", "tags", "paths", "components"):
            self.assertIn(key, frag)
        self.assertEqual(set(frag["paths"]),
                         {R.ROUTE_LIST, R.ROUTE_DETAIL,
                          R.ROUTE_VALIDATE, R.ROUTE_CALL})
        for path, methods in frag["paths"].items():
            operation = next(iter(methods.values()))
            self.assertTrue(operation.get("operationId"), path)
            self.assertIn("200", operation["responses"], path)
            self.assertIn("400", operation["responses"], path)
        schemas = frag["components"]["schemas"]
        for name in ("ValidationIssue", "ToolSummary", "ToolListResponse",
                     "ToolDetailResponse", "ValidationResult",
                     "ToolCallRequest", "ToolCallResult", "ErrorResponse"):
            self.assertIn(name, schemas)

    def test_i18n_terms_have_all_languages_and_same_placeholders(self):
        langs = {"zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW"}
        for key, item in R.I18N_TERMS.items():
            self.assertTrue(key.startswith("tools2."), key)
            self.assertEqual(set(item), langs, key)
            expected = _fields(item["zh"])
            for lang in langs:
                self.assertEqual(_fields(item[lang]), expected, "%s/%s" % (key, lang))

    def test_routes_table_covers_four_routes(self):
        self.assertEqual({(m, p) for m, p, _ in R.ROUTES},
                         {("GET", R.ROUTE_LIST), ("GET", R.ROUTE_DETAIL),
                          ("POST", R.ROUTE_VALIDATE), ("POST", R.ROUTE_CALL)})

    def test_result_helpers_are_real(self):
        self.assertTrue(callable(execute))
        self.assertTrue(result_ok("ok"))


def _fields(text):
    names = set()
    for _literal, field, _spec, _conv in string.Formatter().parse(text):
        if field:
            names.add(field.split(".")[0].split("[")[0])
    return names


if __name__ == "__main__":
    unittest.main()
