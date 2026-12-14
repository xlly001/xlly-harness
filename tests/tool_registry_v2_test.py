# -*- coding: utf-8 -*-
"""`core/tool_registry_v2.py` 的验收用例（新文件，待登记进 run_quick）。"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-toolreg2-test-")

_HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _HARNESS not in sys.path:
    sys.path.insert(0, _HARNESS)

from xlly_harness.core import tool_registry_v2 as V  # noqa: E402
from xlly_harness.tools import registry  # noqa: E402


def _sub(code):
    """在干净子进程里跑一段代码，返回其最后一行 JSON。"""
    env = dict(os.environ)
    env["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-toolreg2-sub-")
    payload = "import json,os,sys\nsys.path.insert(0, %r)\n%s" % (_HARNESS, code)
    out = subprocess.run([sys.executable, "-c", payload], capture_output=True,
                         text=True, env=env, cwd=_HARNESS, timeout=180)
    if out.returncode != 0:
        raise AssertionError("subprocess rc=%s stderr=%s"
                             % (out.returncode, out.stderr[-2000:]))
    return json.loads(out.stdout.strip().splitlines()[-1])


class ListDomainsTest(unittest.TestCase):
    def test_覆盖全部工具模块且每个模块只属一个域(self):
        domains = V.list_domains()
        counted = [m for d in domains.values() for m in d["modules"]]
        self.assertEqual(len(counted), len(set(counted)), "模块在分区里重复出现")
        from xlly_harness.tools import _tool_module_names
        self.assertEqual(len(counted), len(_tool_module_names()))

    def test_清单字段自洽(self):
        for name, item in V.list_domains().items():
            self.assertEqual(item["count"], len(item["modules"]), name)
            self.assertEqual(item["count"], item["loaded"] + item["pending"], name)

    def test_列域不import任何工具模块(self):
        got = _sub(
            "from xlly_harness.core import tool_registry_v2 as V\n"
            "d = V.list_domains()\n"
            "print(json.dumps({'n': len(d),"
            " 'imported': sorted(m for m in sys.modules"
            " if m.startswith('xlly_harness.tools.'))}))"
        )
        self.assertGreater(got["n"], 5)
        self.assertEqual(got["imported"], [], "list_domains 触发了工具模块导入")


class LoadDomainTest(unittest.TestCase):
    def test_单域只import该域的模块(self):
        got = _sub(
            "from xlly_harness.core import tool_registry_v2 as V\n"
            "d = V.list_domains()['git']['modules']\n"
            "res = V.load_domain('git')\n"
            "print(json.dumps({'ok': res['ok'], 'tools': res['tools_registered'],"
            " 'domain': d,"
            " 'newly': res['newly_loaded'], 'already': res['already_loaded'],"
            " 'imported': sorted(m for m in sys.modules"
            " if (m.startswith('xlly_harness.tools.')"
            " or m.startswith('xlly_harness.capabilities.'))"
            " and not m.endswith('.registry'))}))"
        )
        self.assertTrue(got["ok"])
        # 域内 5 个模块全部就位；传递依赖（git_blame -> git_snapshot）可能提前入栈，
        # 因此「本次新导入」只需 ⊆ 域清单。
        self.assertEqual(sorted(got["newly"] + got["already"]), sorted(got["domain"]))
        self.assertTrue(set(got["newly"]).issubset(set(got["domain"])))
        self.assertEqual(got["imported"], sorted(got["domain"]))
        self.assertEqual(got["tools"], len(got["domain"]))

    def test_重复加载是幂等的(self):
        name = min((k for k in V.list_domains() if k != "common"),
                   key=lambda k: len(V.list_domains()[k]["modules"]))
        first = V.load_domain(name)
        second = V.load_domain(name)
        self.assertTrue(first["ok"] and second["ok"])
        self.assertEqual(second["newly_loaded"], [])
        self.assertEqual(sorted(second["already_loaded"]), sorted(first["newly_loaded"]))

    def test_未知域返回结构化错误不抛(self):
        res = V.load_domain("no-such-domain")
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["key"], "toolreg.err.unknown_domain")
        self.assertIn("no-such-domain", res["error"]["text"])

    def test_非字符串域名返回结构化错误(self):
        res = V.load_domain(123)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["key"], "toolreg.err.bad_name")


class StatsTest(unittest.TestCase):
    def test_空载时核心集全部未注册(self):
        got = _sub(
            "from xlly_harness.core import tool_registry_v2 as V\n"
            "s = V.stats()\n"
            "print(json.dumps({'registered': s['core']['registered'],"
            " 'total': s['core']['total'], 'tools': s['tools_registered'],"
            " 'wiring': s['wiring']}))"
        )
        self.assertEqual(got["registered"], 0)
        self.assertGreater(got["total"], 0)
        self.assertEqual(got["tools"], 0)
        self.assertEqual(got["wiring"], "pending")

    def test_加载完全部域后核心集无缺口(self):
        for name in V.list_domains():
            V.load_domain(name)
        s = V.stats()
        self.assertEqual(s["core"]["missing"], [])
        self.assertEqual(s["modules_loaded"], s["modules_total"])
        self.assertEqual(s["tools_registered"], len(registry.TOOL_MAP))
        self.assertGreater(s["tools_registered"], 500)

    def test_最小核心域集合仍覆盖全部核心工具(self):
        """漂移守卫：CORE_TOOLS 变了，MIN_CORE_DOMAINS 必须跟着改。"""
        domains = V.list_domains()
        for name in V.MIN_CORE_DOMAINS:
            self.assertIn(name, domains)
            self.assertTrue(V.load_domain(name)["ok"])
        self.assertEqual(V.stats()["core"]["missing"], [])


class I18nTest(unittest.TestCase):
    def test_词条覆盖十个语种(self):
        for key, item in V.TERMS.items():
            self.assertEqual(sorted(item), sorted(V.LANGS), key)

    def test_显式语种与插值(self):
        text = V.t("toolreg.err.unknown_domain", lang="en", name="x", domains="a, b")
        self.assertIn("x", text)
        self.assertIn("a, b", text)
        self.assertEqual(V.t("no.such.key"), "no.such.key")

    def test_插值缺参不抛(self):
        self.assertIsInstance(V.t("toolreg.err.unknown_domain", lang="ja"), str)


if __name__ == "__main__":
    unittest.main(verbosity=2)
