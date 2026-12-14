#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/redaction_test.py — D4.5 脱敏测试（满分计划判据原文要求此文件名）。

覆盖：
  1. logger.redact：sk-/adm- 前缀、Authorization Bearer、api_key/token/password/secret。
  2. config_loader.redact：openai.api_key / vault.password / providers.*.api_key 脱敏，
     且不影响其它配置字段。
  3. history_db.save_messages：会话历史落库前统一脱敏（真实临时 SQLite）。
  4. auto_approve._write_audit：审计日志落盘脱敏（Authorization/sk-/token 抹掉）。
  5. runlog 取证账本：字段只记 token 计数/标题/状态，不含模型请求体（不脱敏是刻意决策）。

用法：python tests/redaction_test.py    （退出码 0 = 全通过）
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

HARNESS = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if HARNESS not in sys.path:
    sys.path.insert(0, HARNESS)


class LoggerRedact(unittest.TestCase):

    def test_prefix_credentials(self):
        from xlly_harness import logger
        for s in ("sk-abc1234567890", "adm-xly-local-1",
                  "prefix-sk-abcdef then rest"):
            out = logger.redact(s)
            self.assertIn("***", out)
            self.assertNotIn("abc1234567890", out)

    def test_authorization_bearer(self):
        from xlly_harness import logger
        s = "Authorization: Bearer xyz-token-999"
        out = logger.redact(s)
        self.assertNotIn("xyz-token-999", out)
        self.assertIn("***", out)

    def test_key_value_pairs(self):
        from xlly_harness import logger
        cases = {
            "api_key=sk-qq12345678": "sk-qq12345678",
            '"api_key": "sk-qq12345678"': "sk-qq12345678",
            "token: abcdef1234567890": "abcdef1234567890",
            "password=super-secret-pw": "super-secret-pw",
            "secret = 0987654321ab": "0987654321ab",
        }
        for s, secret in cases.items():
            out = logger.redact(s)
            self.assertNotIn(secret, out)
            self.assertIn("***", out)

    def test_benign_text_unchanged(self):
        from xlly_harness import logger
        s = "正常日志：今天完成了 3 个任务，一切顺利。"
        self.assertEqual(logger.redact(s), s)


class ConfigLoaderRedact(unittest.TestCase):

    def test_redact_masks_sensitive_paths_only(self):
        from xlly_harness import config_loader as cl
        cfg = {
            "openai": {"api_key": "sk-plain-secret-1", "base_url": "https://api/x"},
            "vault": {"password": "vault-pw-2"},
            "providers": {"xiaomi": {"api_key": "sk-mx-3", "base_url": "https://b"}},
            "model": {"name": "deepseek", "temperature": 0.7},
        }
        out = cl.redact(cfg)
        self.assertNotIn("sk-plain-secret-1", json.dumps(out))
        self.assertNotIn("vault-pw-2", json.dumps(out))
        self.assertNotIn("sk-mx-3", json.dumps(out))
        # 原 cfg 不受影响（返回的是副本）
        self.assertEqual(cfg["openai"]["api_key"], "sk-plain-secret-1")
        # 非敏感字段保持原样
        self.assertEqual(out["model"]["name"], "deepseek")
        self.assertEqual(out["openai"]["base_url"], "https://api/x")


class HistoryDbRedact(unittest.TestCase):

    def setUp(self):
        from xlly_harness import config as cfg
        self._orig_session_dir = getattr(cfg, "SESSION_DIR", None)
        self._tmp = tempfile.TemporaryDirectory()
        cfg.SESSION_DIR = self._tmp.name
        # 重置历史 DB 连接缓存，让它指向新的临时库
        from xlly_harness.storage import history_db as hdb
        hdb._CONN = None
        hdb._CONN_PATH = None

    def tearDown(self):
        from xlly_harness import config as cfg
        if self._orig_session_dir is not None:
            cfg.SESSION_DIR = self._orig_session_dir
        else:
            try:
                delattr(cfg, "SESSION_DIR")
            except AttributeError:
                pass
        from xlly_harness.storage import history_db as hdb
        try:
            hdb._CONN.close()
        except Exception:
            pass
        hdb._CONN = None
        hdb._CONN_PATH = None
        self._tmp.cleanup()

    def test_credentials_redacted_before_sqlite(self):
        from xlly_harness.storage import history_db as hdb
        history = [
            {"role": "user",
             "content": "请用这个钥匙 sk-abc1234567890 调 API"},
            {"role": "assistant",
             "content": '需要认证：Authorization: Bearer tok-12345-6789'},
        ]
        n = hdb.save_messages("ws1", "sn1", history, turn_id="t1")
        self.assertEqual(n, 2)
        # 回读：库里绝不允许出现明文凭据
        rows = hdb.load_messages("ws1", "sn1")
        blob = json.dumps(rows, ensure_ascii=False)
        self.assertNotIn("sk-abc1234567890", blob)
        self.assertNotIn("tok-12345-6789", blob)
        self.assertIn("***", blob)

    def test_benign_history_kept_intact(self):
        from xlly_harness.storage import history_db as hdb
        history = [{"role": "user", "content": "帮我写个排序算法"}]
        hdb.save_messages("ws2", "sn2", history)
        rows = hdb.load_messages("ws2", "sn2")
        self.assertIn("排序算法", json.dumps(rows, ensure_ascii=False))


class AuditRedaction(unittest.TestCase):

    def test_audit_file_has_no_plaintext_credentials(self):
        from xlly_harness.safety import auto_approve
        import re as _re
        rec = {"kind": "approve",
               "cmd": "curl -H 'Authorization: Bearer sk-abcdef123456' "
                      "https://api.example/x?token=secret-val-1"}
        auto_approve._write_audit(rec)
        # 读出审计文件：明文凭据必须被抹掉
        path = auto_approve._audit_path()
        with open(path, encoding="utf-8") as f:
            raw = f.read()
        self.assertNotIn("sk-abcdef123456", raw)
        self.assertNotIn("secret-val-1", raw)
        self.assertNotIn("Bearer sk-", raw)
        json.loads(raw.splitlines()[0])          # 仍是合法 JSON


class RunlogScope(unittest.TestCase):
    """runlog 是哈希链取证账本：断言它的字段不夹带模型请求体/凭据。"""

    def test_step_fields_are_metadata_only(self):
        from xlly_harness.goal_mode import runlog as RL
        import inspect
        src = inspect.getsource(RL.RunLog.step)
        # 记录字段白名单：token 计数/标题/状态/耗时 —— 不含请求体/回复体
        for banned in ("model", "messages", "prompt", "response", "api_key",
                       "authorization"):
            self.assertNotIn(banned, src.lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
