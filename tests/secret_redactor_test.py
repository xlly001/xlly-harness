# -*- coding: utf-8 -*-
"""secret_redactor 回归：六类命中 + 偏移 + 掩码 + 幂等 + 不可逆 + 反例。

运行：
    python -m unittest tests.secret_redactor_test -v
    python tests/secret_redactor_test.py        # 追加混合样本对照输出

验收口径（与任务书逐条对应）：
  1. 六类：api_key / pem / email / phone（含 +86）/ id_card / url_token；
  2. 每个命中给 ``(类别, (起, 止), 掩码)``，掩码保留首尾各 2–4 字符；
  3. 幂等：对脱敏结果再跑一次零变化、零命中；
  4. 不可逆：命中列表 repr 与脱敏文本都不含完整原文；
  5. 反例：普通英文句子、纯数字时间戳（10/13 位）、Git 短提交号（7–8 位
     十六进制）逐条必须 0 命中；
  6. 重叠去重：身份证里的 11 位手机号形态、URL 参数被通用赋值规则二次命中，
     都只能算一处。

只读被测模块；本测试不写盘，故不需要数据根；``XLLY_LANG`` 固定 zh，
让 ``summary()`` / ``category_label()`` 的断言可复现。
"""
import os
import sys
import unittest

os.environ["XLLY_LANG"] = "zh"

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import secret_redactor as SR  # noqa: E402

#: 混合样本：正常文本 + 六类敏感项各一处。
SAMPLE = (
    "Build 077 finished at 2026-11-10T12:00:00Z; commit deadbeef is clean.\n"
    "Contact alice@example.com or +86 13800138000 for the rollout.\n"
    "Owner id 11010519491231002X, api_key: sk-proj-abcdefghijklmnop1234\n"
    "Callback: https://cb.example.test/x?token=abcdefghij&next=1\n"
    "-----BEGIN RSA PRIVATE KEY-----\n"
    "MIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy1tPf9Cnzj4p4WGeKLs1Pt8Qu\n"
    "-----END RSA PRIVATE KEY-----\n"
    "Nothing secret on this line.\n"
)

#: 完整原文片段（用于「脱敏结果里不得再出现」的断言）。
SECRETS = (
    "alice@example.com",
    "+86 13800138000",
    "11010519491231002X",
    "sk-proj-abcdefghijklmnop1234",
    "abcdefghij",
    "MIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy1tPf9Cnzj4p4WGeKLs1Pt8Qu",
)


def _kinds(hits):
    return [h.kind for h in hits]


class SingleKindTest(unittest.TestCase):
    """六类各自命中一次，并核对类别、偏移与掩码形状。"""

    def test_01_api_key_vendor_prefix(self):
        text = "key=sk-proj-abcdefghijklmnop1234;"
        hits = SR.find_hits(text)
        self.assertEqual(_kinds(hits), [SR.KIND_API_KEY])
        hit = hits[0]
        self.assertEqual(text[hit.start:hit.end],
                         "sk-proj-abcdefghijklmnop1234")
        self.assertEqual(hit.mask, "sk-p***1234")
        self.assertEqual(tuple(hit), (SR.KIND_API_KEY, hit.span, hit.mask))

    def test_02_api_key_assignment_keeps_key_name(self):
        text = "token: abcdefghijklmnop1234"
        hits = SR.find_hits(text)
        self.assertEqual(_kinds(hits), [SR.KIND_API_KEY])
        self.assertEqual(hits[0].mask, "token: abcd***1234")

    def test_03_api_key_bearer(self):
        text = "Authorization: Bearer abcdefghijklmnop1234"
        hits = SR.find_hits(text)
        self.assertEqual(_kinds(hits), [SR.KIND_API_KEY])
        self.assertEqual(hits[0].mask, "Bearer abcd***1234")

    def test_04_pem_private_key_block(self):
        text = SAMPLE
        hits = [h for h in SR.find_hits(text) if h.kind == SR.KIND_PEM]
        self.assertEqual(len(hits), 1)
        self.assertTrue(text[hits[0].start:].startswith("-----BEGIN RSA"))
        self.assertTrue(text[:hits[0].end].endswith("PRIVATE KEY-----"))
        self.assertEqual(hits[0].mask, "----***----")

    def test_05_email(self):
        hits = SR.find_hits("mail alice@example.com now")
        self.assertEqual(_kinds(hits), [SR.KIND_EMAIL])
        self.assertEqual(hits[0].mask, "al***om")

    def test_06_phone_plain_and_plus86(self):
        plain = SR.find_hits("tel 13800138000 done")
        self.assertEqual(_kinds(plain), [SR.KIND_PHONE])
        self.assertEqual(plain[0].mask, "138***000")

        intl = SR.find_hits("tel +86 13800138000 done")
        self.assertEqual(_kinds(intl), [SR.KIND_PHONE])
        self.assertEqual(intl[0].mask, "+86***000")

    def test_07_id_card_18_and_15(self):
        h18 = SR.find_hits("id 11010519491231002X end")
        self.assertEqual(_kinds(h18), [SR.KIND_ID_CARD])
        self.assertEqual(h18[0].mask, "110***02X")

        h15 = SR.find_hits("old id 110105491231002 end")
        self.assertEqual(_kinds(h15), [SR.KIND_ID_CARD])
        self.assertEqual(h15[0].mask, "110***002")

    def test_08_url_token_keeps_param_name(self):
        text = "https://cb.example.test/x?token=abcdefghij&next=1"
        hits = SR.find_hits(text)
        self.assertEqual(_kinds(hits), [SR.KIND_URL_TOKEN])
        self.assertEqual(hits[0].mask, "?token=ab***ij")


class OverlapTest(unittest.TestCase):
    """重叠候选只能保留一处，且保留更靠前/更长的那一处。"""

    def test_01_id_card_beats_inner_phone_shape(self):
        text = "id=11010519491231002X phone=13800138000"
        hits = SR.find_hits(text)
        self.assertEqual(_kinds(hits), [SR.KIND_ID_CARD, SR.KIND_PHONE])
        self.assertEqual(text[hits[0].start:hits[0].end],
                         "11010519491231002X")

    def test_02_url_token_beats_generic_assignment(self):
        text = "https://x.test/cb?token=abcdefghijklmnop1234"
        hits = SR.find_hits(text)
        self.assertEqual(_kinds(hits), [SR.KIND_URL_TOKEN])
        self.assertEqual(hits[0].mask, "?token=ab***34")


class IdempotencyTest(unittest.TestCase):
    """对脱敏结果再跑一次必须零变化、零命中。"""

    def test_01_mixed_sample_idempotent(self):
        once, hits = SR.redact(SAMPLE)
        self.assertEqual(len(hits), 6)
        twice, hits2 = SR.redact(once)
        self.assertEqual(once, twice)
        self.assertEqual(hits2, [])

    def test_02_each_kind_idempotent(self):
        cases = (
            "sk-proj-abcdefghijklmnop1234",
            "token: abcdefghijklmnop1234",
            "alice@example.com",
            "+86 13800138000",
            "11010519491231002X",
            "https://x.test/cb?token=abcdefghij",
            "-----BEGIN RSA PRIVATE KEY-----\nQUJD\n-----END RSA PRIVATE KEY-----",
        )
        for case in cases:
            once, hits = SR.redact(case)
            self.assertTrue(hits, case)
            twice, hits2 = SR.redact(once)
            self.assertEqual(once, twice, case)
            self.assertEqual(hits2, [], case)


class IrreversibilityTest(unittest.TestCase):
    """脱敏文本与命中列表都不得携带完整原文。"""

    def test_01_no_full_secret_in_output_or_repr(self):
        redacted, hits = SR.redact(SAMPLE)
        for secret in SECRETS:
            self.assertNotIn(secret, redacted)
            self.assertNotIn(secret, repr(hits))

    def test_02_middle_of_match_not_in_mask(self):
        redacted, hits = SR.redact(SAMPLE)
        for hit in hits:
            original = SAMPLE[hit.start:hit.end]
            middle = original[1:-1]
            self.assertNotIn(middle, hit.mask)
            self.assertNotIn(middle, redacted)

    def test_03_type_error_does_not_echo_input(self):
        with self.assertRaises(TypeError) as ctx:
            SR.find_hits(13800138000)
        msg = str(ctx.exception)
        self.assertIn("expects str", msg)
        self.assertNotIn("13800138000", msg)


class FalsePositiveTest(unittest.TestCase):
    """误伤反例：必须逐条 0 命中。"""

    def test_01_plain_english_sentence(self):
        text = ("The quick brown fox jumps over the lazy dog while the "
                "release notes are being reviewed by the team.")
        self.assertEqual(SR.find_hits(text), [])

    def test_02_word_token_without_assignment(self):
        self.assertEqual(
            SR.find_hits("Please rotate the token after this incident."), [])

    def test_03_numeric_timestamps_10_and_13_digits(self):
        self.assertEqual(SR.find_hits("ts=1700000000"), [])
        self.assertEqual(SR.find_hits("ts_ms=1700000000000"), [])

    def test_04_git_short_hash_7_and_8_hex(self):
        self.assertEqual(SR.find_hits("commit a1b2c3d"), [])
        self.assertEqual(SR.find_hits("commit deadbeef"), [])
        self.assertEqual(SR.find_hits("see a1b2c3d4 for details"), [])

    def test_05_iso_datetime_and_plain_number(self):
        self.assertEqual(SR.find_hits("at 2026-11-10T12:00:00Z"), [])
        self.assertEqual(SR.find_hits("serial 123456789012345"), [])


class DisplayI18nTest(unittest.TestCase):
    """展示文本走 i18n key；zh 兜底可用（正式词条见交付说明）。"""

    def test_01_category_label(self):
        self.assertEqual(SR.category_label(SR.KIND_API_KEY), "API 密钥/令牌")
        self.assertEqual(SR.category_label("unknown_kind"), "unknown_kind")

    def test_02_summary_none_and_count(self):
        self.assertEqual(SR.summary([]), "未发现敏感信息")
        _text, hits = SR.redact(SAMPLE)
        self.assertEqual(SR.summary(hits), "已脱敏 6 处敏感信息")


def _demo():
    """混合样本处理前后对照（仅在直接运行时打印）。"""
    redacted, hits = SR.redact(SAMPLE)
    print("\n" + "=" * 68)
    print("[BEFORE]")
    print("=" * 68)
    print(SAMPLE)
    print("=" * 68)
    print("[AFTER]")
    print("=" * 68)
    print(redacted)
    print("=" * 68)
    print("[HITS] %d" % len(hits))
    for hit in hits:
        print("  %-9s %-12s %s" % (hit.kind, str(hit.span), hit.mask))
    print("  " + SR.summary(hits))


if __name__ == "__main__":
    _RESULT = unittest.main(exit=False, verbosity=2).result
    _demo()
    sys.exit(0 if _RESULT.wasSuccessful() else 1)
