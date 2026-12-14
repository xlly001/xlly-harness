"""D4.5 插件信任与脱敏 — 测试。

覆盖：
  1. HMAC 签名/校验闭环（sign -> verify True；篡改 -> False；未签名 -> False）
  2. 未配置 secret 时校验恒过（向后兼容，零行为变化）
  3. hotload 信任门：未签名/被篡改插件拒绝加载并隔离（不进注册表）
  4. 审计日志落盘脱敏（Authorization / sk- / token= 抹掉）
"""
import json
import os
import sys
import tempfile
import unittest

HARNESS = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if HARNESS not in sys.path:
    sys.path.insert(0, HARNESS)


class _Isolated(unittest.TestCase):
    """共享的临时插件目录 + 签名密钥。每个测试结束后还原 config 属性。"""

    SECRET = "test-secret-" + "x" * 32

    def setUp(self):
        from xlly_harness import config as cfg
        self._orig_dir = getattr(cfg, "PLUGIN_DIR", None)
        self._orig_cfg = getattr(cfg, "CFG", None)
        self._tmp = tempfile.TemporaryDirectory()
        cfg.PLUGIN_DIR = self._tmp.name
        cfg.CFG = {"plugins": {"hmac_secret": self.SECRET}}

    def tearDown(self):
        from xlly_harness import config as cfg
        if self._orig_dir is not None:
            cfg.PLUGIN_DIR = self._orig_dir
        else:
            try:
                delattr(cfg, "PLUGIN_DIR")
            except AttributeError:
                pass
        cfg.CFG = self._orig_cfg
        # 清掉测试注册的工具与模块，避免污染其它测试
        from xlly_harness.tools import registry
        from xlly_harness import hotload
        for mod in [m for m in sys.modules if m.startswith("xlly_plugin_")]:
            names = registry.tools_of_module(mod)
            if names:
                registry.remove_tools(names)
            sys.modules.pop(mod, None)
        hotload.reset()
        self._tmp.cleanup()

    def _write_plugin(self, name, code):
        from xlly_harness import plugin_state
        path = os.path.join(plugin_state._dir(), name + ".py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        return path


PLUGIN_SRC = '''PLUGIN = {"name": "demo", "version": "1.0", "desc": "t"}

def register(tool):
    @tool("demo_hello", "t", {}, [])
    def _demo_hello():
        return "hi"
'''


class HMACTrust(_Isolated):

    def test_sign_then_verify_ok(self):
        from xlly_harness import plugin_state
        path = self._write_plugin("demo", PLUGIN_SRC)
        ok, msg = plugin_state.sign_plugin("demo")
        self.assertTrue(ok, msg)
        ok, why = plugin_state.verify_plugin(path)
        self.assertTrue(ok, why)

    def test_tampered_file_rejected(self):
        from xlly_harness import plugin_state
        path = self._write_plugin("demo", PLUGIN_SRC)
        plugin_state.sign_plugin("demo")
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n# tamper")
        ok, why = plugin_state.verify_plugin(path)
        self.assertFalse(ok)
        self.assertIn("篡改", why)

    def test_unsigned_rejected_fail_closed(self):
        from xlly_harness import plugin_state
        path = self._write_plugin("demo", PLUGIN_SRC)
        ok, why = plugin_state.verify_plugin(path)
        self.assertFalse(ok)
        self.assertIn("未签名", why)

    def test_no_secret_means_verify_passes(self):
        from xlly_harness import plugin_state
        from xlly_harness import config as cfg
        cfg.CFG = {}
        path = self._write_plugin("demo", PLUGIN_SRC)
        ok, why = plugin_state.verify_plugin(path)
        self.assertTrue(ok, why)

    def test_sign_requires_secret(self):
        from xlly_harness import plugin_state
        from xlly_harness import config as cfg
        cfg.CFG = {}
        self._write_plugin("demo", PLUGIN_SRC)
        ok, msg = plugin_state.sign_plugin("demo")
        self.assertFalse(ok)
        self.assertIn("未配置", msg)

    def test_signature_survives_state_roundtrip(self):
        from xlly_harness import plugin_state
        path = self._write_plugin("demo", PLUGIN_SRC)
        plugin_state.sign_plugin("demo")
        state = plugin_state.load_state()
        self.assertIn("demo", state.get("hmacs", {}))
        self.assertTrue(len(state["hmacs"]["demo"]) == 64)  # sha256 hex


class HotloadTrustGate(_Isolated):

    def _reload(self, path):
        from xlly_harness import hotload
        return hotload._reload_one(path, "xlly_plugin_demo", "plugin")

    def test_unsigned_plugin_blocked_and_isolated(self):
        from xlly_harness import plugin_state
        from xlly_harness.tools import registry
        path = self._write_plugin("demo", PLUGIN_SRC)
        res = self._reload(path)
        self.assertFalse(res["ok"])
        self.assertIn("信任校验未通过", res["error"])
        # 隔离：没有注册任何工具
        self.assertEqual(registry.tools_of_module("xlly_plugin_demo"), [])

    def test_signed_plugin_loads(self):
        from xlly_harness import plugin_state
        from xlly_harness.tools import registry
        path = self._write_plugin("demo", PLUGIN_SRC)
        plugin_state.sign_plugin("demo")
        res = self._reload(path)
        self.assertTrue(res["ok"], res["error"])
        self.assertIn("demo_hello", registry.tools_of_module("xlly_plugin_demo"))

    def test_tampered_signed_plugin_blocked(self):
        from xlly_harness import plugin_state
        from xlly_harness.tools import registry
        path = self._write_plugin("demo", PLUGIN_SRC)
        plugin_state.sign_plugin("demo")
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n# tamper")
        res = self._reload(path)
        self.assertFalse(res["ok"])
        self.assertIn("信任校验未通过", res["error"])
        self.assertEqual(registry.tools_of_module("xlly_plugin_demo"), [])


class AuditRedaction(_Isolated):

    def test_audit_line_redacted(self):
        from xlly_harness.safety import auto_approve
        rec = {"cmd": "curl -H 'Authorization: Bearer sk-abcdef123456' "
                      "https://api/x?token=ghijklm"}
        line = json.dumps(rec, ensure_ascii=False)
        out = auto_approve._redact(line)
        self.assertNotIn("sk-abcdef123456", out)
        self.assertNotIn("Bearer sk-", out)
        self.assertNotIn("ghijklm", out)
        # 结构不能被破坏：仍是合法 JSON
        json.loads(out)

    def test_logger_redact_covers_keys(self):
        from xlly_harness import logger
        cases = [
            "Authorization: Bearer abc-123-token",
            "api_key=sk-9876543210",
            "token: qwerty123456",
            "password=sup3rs3cret",
            "key=adm-xly-0001",
        ]
        for s in cases:
            out = logger.redact(s)
            self.assertNotEqual(out, s, f"应当脱敏：{s}")
            self.assertIn("***", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
