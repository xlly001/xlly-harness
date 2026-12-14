# -*- coding: utf-8 -*-
"""保险库 AEAD v2（S4）：标准 AEAD + v1 兼容 + 缺库显式降级。

背景：`vault.py` 原来是**自研流密码**（SHA256 计数器 + HMAC-SHA256）。它有 MAC、
随机 nonce、常量时间比较，不算裸奔；但它不是标准 AEAD，没有 associated data，
也没有版本位 —— 一旦要换算法，旧库和新库无法共存。

0.44.2 起：
  · 有 `cryptography` 时写 **AES-256-GCM**（AAD = `xlly-vault/2`），密文带
    `XL2\\0` 前缀；
  · 缺库时**如实降级**回 v1 自研流密码（`optional_deps` 早就登记了这条后果）；
  · `decrypt_dict` 同时读 v1 / v2 —— 升级不需要一次性迁移所有机器。

本测试钉住六件事：
1. 往返一致（两种环境都必须成立）；
2. 错误密码抛 `ValueError`；
3. v1 老库仍能解；
4. 篡改任何一字节都被 MAC/AEAD 拦住；
5. 纯 v2 库在缺库机器上给出**可照做**的错误（不是"密码错误"）；
6. `XLLY_NO_OPTIONAL=1` 时写入降级为 v1，且解密照常。

运行：python tests/vault_aead_test.py
"""
import atexit
import base64
import os
import sys
import tempfile

# 先隔离数据根再导入包：`_qnote`（GCM 校验失败留痕）会写数据根，
# 不能让自测污染真实 `data/`。
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-vaead-")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness import vault as V          # noqa: E402

FAILS = []
DATA = {"openai_api_key": "sk-fake-not-real",
        "note": "中文也要能往返：钥匙与保险箱"}


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _expect_value_error(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except ValueError as e:
        return str(e)
    except Exception as e:                                   # noqa: BLE001
        return "错误类型 %s：%s" % (type(e).__name__, e)
    return ""


def _tamper(blob):
    raw = bytearray(base64.b64decode(blob))
    raw[-1] ^= 0x01                     # 改最后一个字节（CT 尾部/tag）
    return base64.b64encode(bytes(raw)).decode("ascii")


def main():
    has_aes = V._aesgcm()[0] is not None

    print("[T1] 格式位")
    blob = V.encrypt_dict(DATA, "pw-1")
    fmt = V.detect_format(blob)
    check("有库写 v2 / 缺库写 v1", fmt == ("v2" if has_aes else "v1"),
          "detect=%s has_aes=%s" % (fmt, has_aes))
    check("detect_format 对垃圾返回 ?", V.detect_format("!!!not-base64!!!") == "?",
          V.detect_format("!!!not-base64!!!"))

    print("\n[T2] 往返一致")
    check("密文可解回原值", V.decrypt_dict(blob, "pw-1") == DATA,
          V.decrypt_dict(blob, "pw-1"))
    check("中文/非 ASCII 未被转义破坏",
          V.decrypt_dict(blob, "pw-1").get("note") == DATA["note"])
    check("两次加密盐不同（密文不相等）", V.encrypt_dict(DATA, "pw-1") != blob)

    print("\n[T3] 错误密码")
    err = _expect_value_error(V.decrypt_dict, blob, "pw-wrong")
    check("抛 ValueError 且原因可读", bool(err), err)
    check("原因含「密码错误或密文损坏」", "密码错误或密文损坏" in err, err)

    print("\n[T4] v1 老库兼容")
    v1 = V._encrypt_v1(DATA, "pw-1")
    check("v1 格式被识别为 v1", V.detect_format(v1) == "v1", V.detect_format(v1))
    check("v1 能解回原值", V.decrypt_dict(v1, "pw-1") == DATA)
    check("v1 错密码也被拦住", "密码错误" in _expect_value_error(V.decrypt_dict, v1, "x"))

    print("\n[T5] 篡改检测")
    bad = _tamper(blob)
    check("翻转一个字节后解不开", bool(_expect_value_error(V.decrypt_dict, bad, "pw-1")))
    bad_v1 = _tamper(v1)
    check("v1 翻转一个字节后也解不开",
          bool(_expect_value_error(V.decrypt_dict, bad_v1, "pw-1")))

    print("\n[T6] v2 库 + 缺库机器：要给可照做的错误，不许说『密码错误』")
    if has_aes:
        real = V._aesgcm
        V._aesgcm = lambda: (None, "模拟：本机没装 cryptography")
        try:
            msg = _expect_value_error(V.decrypt_dict, blob, "pw-1")
        finally:
            V._aesgcm = real
        check("错误说明缺的是 cryptography", "cryptography" in msg, msg)
        check("没有伪装成密码错误", "密码错误" not in msg, msg)
    else:
        print("  [--] 本机无 cryptography，跳过（T6 针对『有库写的库拿到缺库机器』）")

    print("\n[T7] XLLY_NO_OPTIONAL=1 强制降级")
    from xlly_harness import optional_deps as OD
    old_env = os.environ.get(OD.ENV_DISABLE)
    old_cache = dict(OD._CACHE)
    try:
        os.environ[OD.ENV_DISABLE] = "1"
        OD._CACHE.clear()
        low = V.encrypt_dict(DATA, "pw-2")
        check("降级写入的是 v1", V.detect_format(low) == "v1", V.detect_format(low))
        check("降级密文照常可解", V.decrypt_dict(low, "pw-2") == DATA)
    finally:
        if old_env is None:
            os.environ.pop(OD.ENV_DISABLE, None)
        else:
            os.environ[OD.ENV_DISABLE] = old_env
        OD._CACHE.clear()
        OD._CACHE.update(old_cache)

    if FAILS:
        print("\n失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("\n保险库 AEAD v2 测试通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
