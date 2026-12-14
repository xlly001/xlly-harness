# -*- coding: utf-8 -*-
"""配置面密钥卫生回归（B7 P0：import / list / set 三条连锁问题）。

背景
----
B7 对 61 个工具的实测发现同一块配置面有三条出口：

1. `export_config` 导出的是遮罩值 `sk-REA...7890`，再 `import_config` 会把
   占位符当有效 key 写回（非会话时直接覆盖 secrets.toml 的真 key）；
   `merge` 参数完全未用，`models.custom` 这类嵌套表整段丢失。
2. `list_config_items` 明文输出 `api_key = 'sk-REALKEY...'`，密钥进上下文。
3. `set_config` 回显未脱敏的旧 key。

本套件钉住修复后的契约：
- 导出物里的遮罩值带 `REDACTED_PREFIX`，导入侧识别并拒绝；
- 写入侧（set_value / save_overlay）兜底拒绝占位符；
- merge 真正生效（深合并、保留未被覆盖的嵌套项）；
- 脱敏只有 `config_loader.redact` 一个出口；
- 反向：普通配置项在列表/导出/回显里必须原样可见。

运行：python tests/config_tools_redaction_test.py -v
"""
import json
import os
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="xlly-cfgredact-")
os.environ["XLLY_DATA"] = _TMP
os.environ.setdefault("XLLY_UI", "plain")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness import config_loader as cl                 # noqa: E402
from xlly_harness.tools import config_tools as ct          # noqa: E402
from xlly_harness.state import STATE                        # noqa: E402

REAL_KEY = "sk-REAL-0123456789-ABCDEFGH"
REAL_KEY2 = "sk-REAL2-9876543210-ZYXWVUTS"
# mask_secret(REAL_KEY) == "sk-REA...EFGH"
MASKED_LEGACY = cl.mask_secret(REAL_KEY)


def _load_cfg():
    return cl.load()


class _Base(unittest.TestCase):
    def setUp(self):
        # 强制走「非会话」全局写入分支，避免测试进程里有活动会话。
        self._orig_state = dict(STATE)
        STATE.clear()
        cl.set_value("openai", "api_key", REAL_KEY)

    def tearDown(self):
        STATE.clear()
        STATE.update(self._orig_state)


class MaskRulesTest(unittest.TestCase):
    def test_secret_key_names(self):
        for k in ("api_key", "token", "password", "refresh_token", "db_password"):
            self.assertTrue(cl.is_secret_key(k), k)
        for k in ("max_tokens", "temperature", "base_url"):
            self.assertFalse(cl.is_secret_key(k), k)

    def test_redact_masks_flat_and_nested(self):
        cfg = {
            "openai": {"api_key": REAL_KEY},
            "agents": {"token": REAL_KEY},
            "models": {"custom": {"m1": {"api_key": REAL_KEY}}},
            "model_params": {"max_tokens": 4096},
        }
        out = cl.redact(cfg)
        self.assertEqual(out["openai"]["api_key"], MASKED_LEGACY)
        self.assertNotIn(REAL_KEY, json.dumps(out, ensure_ascii=False))
        # 普通键不被遮（max_tokens 不是 token 键）
        self.assertEqual(out["model_params"]["max_tokens"], 4096)

    def test_mark_makes_placeholder_unmistakable(self):
        out = cl.redact({"openai": {"api_key": REAL_KEY}}, mark=True)
        v = out["openai"]["api_key"]
        self.assertTrue(v.startswith(cl.REDACTED_PREFIX))
        self.assertIn(MASKED_LEGACY, v)
        self.assertNotEqual(v, REAL_KEY)


class PlaceholderDetectTest(unittest.TestCase):
    def test_forms(self):
        self.assertTrue(cl.is_placeholder(cl.REDACTED_PREFIX + MASKED_LEGACY))
        self.assertTrue(cl.is_placeholder(MASKED_LEGACY))       # 旧导出
        self.assertTrue(cl.is_placeholder("***"))
        self.assertFalse(cl.is_placeholder("gpt-4o-mini"))
        self.assertFalse(cl.is_placeholder("https://api.example.com/v1"))
        self.assertFalse(cl.is_placeholder(""))
        self.assertFalse(cl.is_placeholder(0.3))

    def test_find_placeholders_nested(self):
        node = {"openai": {"api_key": MASKED_LEGACY},
                "models": {"custom": {"m": {"api_key": "***"}}},
                "ui": {"pager_lines": 33}}
        got = cl.find_placeholders(node)
        self.assertIn("openai.api_key", got)
        self.assertIn("models.custom.m.api_key", got)
        self.assertNotIn("ui.pager_lines", got)


class WriteGuardTest(_Base):
    def test_set_value_rejects_placeholder(self):
        ok, _old, err = cl.set_value("openai", "api_key", MASKED_LEGACY)
        self.assertFalse(ok)
        self.assertIn("占位符", err or "")
        self.assertEqual(_load_cfg()["openai"]["api_key"], REAL_KEY)

    def test_set_value_rejects_marked_placeholder(self):
        ok, _old, err = cl.set_value(
            "agents", "token", cl.REDACTED_PREFIX + "abcd...wxyz")
        self.assertFalse(ok)
        self.assertIn("占位符", err or "")

    def test_save_overlay_rejects_placeholder(self):
        p = os.path.join(_TMP, "overlay.cfg.toml")
        ok, err = cl.save_overlay(p, "openai", "api_key", MASKED_LEGACY)
        self.assertFalse(ok)
        self.assertIn("占位符", err)
        self.assertFalse(os.path.exists(p) and MASKED_LEGACY in open(
            p, encoding="utf-8").read())


class ImportConfigTest(_Base):
    def _write_json(self, obj):
        fd, p = tempfile.mkstemp(prefix="import-", suffix=".json", dir=_TMP)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        return p

    def test_placeholder_refused_real_key_kept(self):
        p = self._write_json({
            "openai": {"api_key": cl.REDACTED_PREFIX + MASKED_LEGACY},
            "model_params": {"temperature": 0.77},
        })
        msg = ct._import_config(p)
        self.assertIn("拒绝写入", msg)
        self.assertIn("重新提供", msg)
        cfg = _load_cfg()
        self.assertEqual(cfg["openai"]["api_key"], REAL_KEY)
        self.assertAlmostEqual(cfg["model_params"]["temperature"], 0.77)

    def test_legacy_mask_refused(self):
        p = self._write_json({"openai": {"api_key": MASKED_LEGACY}})
        msg = ct._import_config(p)
        self.assertIn("占位符", msg)
        self.assertEqual(_load_cfg()["openai"]["api_key"], REAL_KEY)

    def test_nested_deep_merge_keeps_untouched(self):
        cl.set_value("models", "custom", {"a": {"name": "A", "base_url": "u1"}})
        p = self._write_json({
            "models": {"custom": {"a": {"name": "A2"}, "b": {"name": "B"}}},
            "permission": {"auto": {"default": "ask"}},
        })
        msg = ct._import_config(p)
        self.assertIn("已导入", msg)
        custom = _load_cfg()["models"]["custom"]
        self.assertEqual(custom["a"]["name"], "A2")
        self.assertEqual(custom["a"]["base_url"], "u1")   # 未被覆盖的子项保留
        self.assertEqual(custom["b"]["name"], "B")
        auto = _load_cfg()["permission"]["auto"]
        self.assertEqual(auto["default"], "ask")
        self.assertTrue(auto.get("enabled"))              # 其余自动审批项保留

    def test_merge_false_is_explicit_error(self):
        p = self._write_json({"model_params": {"temperature": 0.2}})
        msg = ct._import_config(p, merge=False)
        self.assertIn("merge=false", msg)
        self.assertNotAlmostEqual(_load_cfg()["model_params"]["temperature"], 0.2)

    def test_unknown_section_skipped(self):
        p = self._write_json({"nope": {"x": 1},
                              "model_params": {"temperature": 0.4}})
        msg = ct._import_config(p)
        self.assertIn("跳过", msg)
        self.assertAlmostEqual(_load_cfg()["model_params"]["temperature"], 0.4)


class ListConfigTest(_Base):
    def test_secret_masked_normal_visible(self):
        cl.set_value("ui", "pager_lines", 33)
        out = ct._list_config_items("openai")
        self.assertNotIn(REAL_KEY, out)
        self.assertIn(MASKED_LEGACY, out)

        out2 = ct._list_config_items("ui", "pager_lines")
        self.assertIn("33", out2)


class SetConfigEchoTest(_Base):
    def test_old_and_new_masked(self):
        out = ct._set_config("openai.api_key", REAL_KEY2)
        self.assertNotIn(REAL_KEY, out, "旧 key 不应回显")
        self.assertNotIn(REAL_KEY2, out, "新 key 不应回显")
        self.assertIn("...", out)
        self.assertEqual(_load_cfg()["openai"]["api_key"], REAL_KEY2)

    def test_placeholder_input_rejected(self):
        out = ct._set_config("openai.api_key", MASKED_LEGACY)
        self.assertIn("占位符", out)
        self.assertEqual(_load_cfg()["openai"]["api_key"], REAL_KEY)


class ExportRoundTripTest(_Base):
    def test_export_marks_and_normal_stays_raw(self):
        cl.set_value("ui", "pager_lines", 44)
        p = os.path.join(_TMP, "export.json")
        msg = ct._export_config(p)
        self.assertIn("已导出", msg)
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        self.assertTrue(data["openai"]["api_key"].startswith(cl.REDACTED_PREFIX))
        self.assertNotIn(REAL_KEY, json.dumps(data, ensure_ascii=False))
        # 反向：普通配置项原样可见（不是遮罩、不是字符串包裹）
        self.assertEqual(data["ui"]["pager_lines"], 44)

    def test_export_then_import_does_not_overwrite(self):
        p = os.path.join(_TMP, "roundtrip.json")
        ct._export_config(p)
        msg = ct._import_config(p)
        self.assertIn("拒绝写入", msg)
        self.assertEqual(_load_cfg()["openai"]["api_key"], REAL_KEY)


if __name__ == "__main__":
    unittest.main(verbosity=2)
