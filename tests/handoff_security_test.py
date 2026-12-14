# -*- coding: utf-8 -*-
"""跨设备会话交接安全层测试：真实 127.0.0.1 socket，不 mock HTTP。

覆盖（对应 AC136.58.1–.8）：
  1. 正确 HMAC 签名通过（push + ping）；
  2. 签名错 → 401 auth_failed，不降级、不落盘；
  3. 时间戳过期 → 409 replay_rejected，不降级；
  4. 同一 nonce 重放 → 拒绝；nonce 落盘后换进程仍拒绝；
  5. 篡改 body 但沿用旧签名 → 401 auth_failed；
  6. 自签 TLS 握手成功并完成 push；
  7. TLS 证书不受信 → tls_error，不降级；非回环无鉴权拒绝启动；
  8. 新增 i18n key zh/en 齐全，PSK 不出现在 repr/异常/返回体。

运行：
    python -m unittest tests.handoff_security_test -v
"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 临时产物与数据根只放 runtime/tmp/handoff-security/（便携根同层约定）。
PORTABLE = os.path.dirname(ROOT)
TMP_ROOT = os.path.join(PORTABLE, "runtime", "tmp", "handoff-security")
os.makedirs(TMP_ROOT, exist_ok=True)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-handoffsec-", dir=TMP_ROOT)

from xlly_harness import i18n                                # noqa: E402
from xlly_harness.core import checkpoint_bundle as CK        # noqa: E402
from xlly_harness.core import handoff_security as HS         # noqa: E402
from xlly_harness.core import handoff_transport as HT        # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures", "tls")
CERT = os.path.join(FIXTURES, "server-cert.pem")
KEY = os.path.join(FIXTURES, "server-key.pem")
OTHER_CERT = os.path.join(FIXTURES, "other-cert.pem")
PSK = "sec-test-psk-9f3a7c"


def make_bundle(session_id: str) -> dict:
    return CK.build(
        {"session_id": session_id, "dag": {}, "results": {}, "context": {},
         "cursor": {}, "pending_approvals": {}, "epoch": 0},
        origin="device-A")


class FixedSecurity(HS.HandoffSecurity):
    """固定时间戳 / nonce 的签名器：真实 HTTP，只把签名输入变成确定值。"""

    def __init__(self, *, fixed_ts=None, fixed_nonce=None, **kwargs):
        super().__init__(**kwargs)
        self._fixed_ts = fixed_ts
        self._fixed_nonce = fixed_nonce

    def sign_headers(self, method, path, body=b"", *, ts=None, nonce=None):
        return super().sign_headers(
            method, path, body,
            ts=self._fixed_ts if ts is None else ts,
            nonce=self._fixed_nonce or nonce)


def post_json(url: str, body: bytes, headers: dict, timeout: float = 5.0):
    """真实 HTTP POST；401/409 也读回 JSON，方便断言失败码。"""
    req = urllib.request.Request(url + HT.PATH_PUSH, data=body,
                                 method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class HandoffSecurityTest(unittest.TestCase):

    def setUp(self):
        self._roots = []

    def tearDown(self):
        for root in self._roots:
            shutil.rmtree(root, ignore_errors=True)

    def root(self, tag: str) -> str:
        root = tempfile.mkdtemp(prefix="case-%s-" % tag, dir=TMP_ROOT)
        self._roots.append(root)
        return root

    # AC136.58.1：正确签名通过
    def test_valid_signature_is_accepted(self):
        root = self.root("ok")
        with HT.HandoffServer(root, security=HS.HandoffSecurity(psk=PSK)) as server:
            client = HT.HandoffClient(server.url,
                                      security=HS.HandoffSecurity(psk=PSK))
            ping = client.ping()
            self.assertTrue(ping["ok"], ping)
            self.assertFalse(ping["degraded"])

            res = client.push(make_bundle("SEC-OK-1"))
            self.assertTrue(res["ok"], res)
            self.assertFalse(res["degraded"])
            self.assertEqual(len(os.listdir(server.inbox)), 1)

    # AC136.58.2：签名错 → 明确鉴权失败，不降级
    def test_wrong_signature_is_rejected(self):
        root = self.root("badsig")
        with HT.HandoffServer(root, security=HS.HandoffSecurity(psk=PSK)) as server:
            res = HT.HandoffClient(
                server.url, security=HS.HandoffSecurity(psk="wrong-psk")).push(
                    make_bundle("SEC-BAD-1"))
            self.assertFalse(res["ok"])
            self.assertFalse(res["degraded"])
            self.assertEqual(res["code"], "auth_failed")
            self.assertTrue(res["notice"])
            self.assertNotEqual(res["notice"], "handoff.transport.auth_failed")
            self.assertEqual(os.listdir(server.inbox), [])

    # AC136.58.3：时间戳过期 → 防重放拒绝，不降级
    def test_expired_timestamp_is_rejected(self):
        root = self.root("stale")
        with HT.HandoffServer(root, security=HS.HandoffSecurity(psk=PSK)) as server:
            stale = FixedSecurity(psk=PSK, fixed_ts=int(time.time()) - 10000)
            res = HT.HandoffClient(server.url, security=stale).push(
                make_bundle("SEC-STALE-1"))
            self.assertFalse(res["ok"])
            self.assertFalse(res["degraded"])
            self.assertEqual(res["code"], "replay_rejected")
            self.assertEqual(os.listdir(server.inbox), [])

    # AC136.58.4：同一 nonce 重放拒绝；nonce 落盘后跨实例仍拒绝
    def test_replayed_nonce_is_rejected(self):
        root = self.root("replay")
        nonce = "replayednonce0001"
        with HT.HandoffServer(root, security=HS.HandoffSecurity(psk=PSK)) as server:
            client = HT.HandoffClient(
                server.url, security=FixedSecurity(psk=PSK, fixed_nonce=nonce))
            first = client.push(make_bundle("SEC-REPLAY-1"))
            self.assertTrue(first["ok"], first)
            second = client.push(make_bundle("SEC-REPLAY-1"))
            self.assertFalse(second["ok"])
            self.assertFalse(second["degraded"])
            self.assertEqual(second["code"], "replay_rejected")
            self.assertEqual(len(os.listdir(server.inbox)), 1)

        # 落盘：换一个服务端实例（新内存缓存）读同一份 nonce 台账仍拒绝
        store = os.path.join(root, "nonces.json")
        with HT.HandoffServer(
                root, security=HS.HandoffSecurity(psk=PSK,
                                                  nonce_path=store)) as s1:
            ok = HT.HandoffClient(
                s1.url, security=FixedSecurity(psk=PSK,
                                               fixed_nonce="disknonce0001")).push(
                    make_bundle("SEC-DISK-1"))
            self.assertTrue(ok["ok"], ok)
        with HT.HandoffServer(
                root, security=HS.HandoffSecurity(psk=PSK,
                                                  nonce_path=store)) as s2:
            bad = HT.HandoffClient(
                s2.url, security=FixedSecurity(psk=PSK,
                                               fixed_nonce="disknonce0001")).push(
                    make_bundle("SEC-DISK-2"))
            self.assertFalse(bad["ok"])
            self.assertEqual(bad["code"], "replay_rejected")

    # AC136.58.5：篡改 body、沿用旧签名 → 鉴权失败
    def test_tampered_body_is_rejected(self):
        root = self.root("tamper")
        with HT.HandoffServer(root, security=HS.HandoffSecurity(psk=PSK)) as server:
            good = json.dumps(make_bundle("SEC-TAMPER-A"),
                              ensure_ascii=False).encode("utf-8")
            bad = json.dumps(make_bundle("SEC-TAMPER-B"),
                             ensure_ascii=False).encode("utf-8")
            headers = {
                "Content-Type": "application/json; charset=utf-8",
                HT.PROTOCOL_HEADER: str(HT.PROTOCOL_VERSION),
            }
            headers.update(HS.HandoffSecurity(psk=PSK).sign_headers(
                "POST", HT.PATH_PUSH, good))
            status, payload = post_json(server.url, bad, headers)
            self.assertEqual(status, 401)
            self.assertEqual(payload.get("code"), "auth_failed")
            self.assertEqual(os.listdir(server.inbox), [])

    # AC136.58.6：自签 TLS 握手成功并完成 push
    def test_tls_self_signed_handshake_and_push(self):
        root = self.root("tls")
        server_sec = HS.HandoffSecurity(psk=PSK, tls_cert=CERT, tls_key=KEY)
        client_sec = HS.HandoffSecurity(psk=PSK, tls_ca=CERT)
        with HT.HandoffServer(root, security=server_sec) as server:
            self.assertTrue(server.url.startswith("https://"), server.url)
            res = HT.HandoffClient(server.url, security=client_sec).push(
                make_bundle("SEC-TLS-1"))
            self.assertTrue(res["ok"], res)
            self.assertFalse(res["degraded"])
            self.assertEqual(len(os.listdir(server.inbox)), 1)

    # AC136.58.7：证书不受信 → tls_error 不降级；非回环无鉴权拒绝启动
    def test_tls_certificate_error_is_explicit_and_bind_guard(self):
        root = self.root("tlserr")
        server_sec = HS.HandoffSecurity(psk=PSK, tls_cert=CERT, tls_key=KEY)
        with HT.HandoffServer(root, security=server_sec) as server:
            wrong_ca = HS.HandoffSecurity(psk=PSK, tls_ca=OTHER_CERT)
            res = HT.HandoffClient(server.url, security=wrong_ca).push(
                make_bundle("SEC-TLS-BAD-1"))
            self.assertFalse(res["ok"])
            self.assertFalse(res["degraded"])
            self.assertEqual(res["code"], "tls_error")
            self.assertTrue(res["notice"])

            # 完全不配 CA 时也不许因为自签失败就明文重试
            bare = HT.HandoffClient(server.url,
                                    security=HS.HandoffSecurity(psk=PSK))
            res2 = bare.push(make_bundle("SEC-TLS-BAD-2"))
            self.assertEqual(res2["code"], "tls_error")
            self.assertFalse(res2["degraded"])
            self.assertEqual(os.listdir(server.inbox), [])

        # 非回环 + 无鉴权：构造即拒绝（不占用端口）
        with self.assertRaises(HS.AuthError):
            HT.HandoffServer(self.root("bind"), host="0.0.0.0")

    # AC136.58.8：i18n zh/en 齐全 + 密钥不泄露 + 环境变量装配
    def test_i18n_keys_and_secret_hygiene(self):
        keys = [
            "handoff.transport.auth_failed",
            "handoff.transport.replay_rejected",
            "handoff.transport.tls_error",
            "handoff.transport.auth_required",
        ]
        i18n.load_all_languages()
        missing = set(i18n.missing_keys())
        for lang in i18n.LANGS:
            for key in keys:
                self.assertNotIn("%s:%s" % (key, lang), missing)
        old = i18n.current()
        try:
            for lang in i18n.LANGS:
                ok, err = i18n.set_language(lang, persist=False)
                self.assertTrue(ok, err)
                for key in keys:
                    text = i18n.t(key, detail="d", host="0.0.0.0")
                    self.assertTrue(text)
                    self.assertNotEqual(text, key)
                    self.assertNotIn(PSK, text)
        finally:
            i18n.set_language(old, persist=False)

        sec = HS.HandoffSecurity(psk=PSK)
        self.assertNotIn(PSK, repr(sec))
        self.assertNotIn(PSK, str(HS.AuthError("bad_signature")))

        os.environ["XLLY_HANDOFF_PSK"] = PSK
        try:
            from_env = HS.HandoffSecurity.from_env_or_secrets()
            self.assertTrue(from_env.require_auth)
            self.assertNotIn(PSK, repr(from_env))
        finally:
            os.environ.pop("XLLY_HANDOFF_PSK", None)


if __name__ == "__main__":
    unittest.main()
