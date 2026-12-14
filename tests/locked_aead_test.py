# -*- coding: utf-8 -*-
"""xllypkg 加密格式 v2（AEAD）+ v1 旧包兼容 + 缺 cryptography 时的降级。

为什么要有这套
--------------
`scripts/xlly_locked.py` 的包格式从「自研 SHAKE256 流密码 + HMAC」换成
「cryptography 的 AEAD（AES-256-GCM 优先，ChaCha20-Poly1305 回退）」，但
**服务器上已有的旧包不能变成砖**。这条改造有三个容易静默出错的点，全部钉住：

A) v2 往返：magic=XLLYPKG2 / 版本 / nonce 随机 / AAD 绑定包头与包名；改一字节必拒。
B) v1 兼容：旧格式（SHAKE256、纯 Python ChaCha20）仍能解；dist/ 里的真实旧包
   仍被 `info()` 认作 v1（真实解密另用口令在部署冒烟里验，测试不碰口令文件）。
C) 缺库降级：`XLLY_NO_OPTIONAL=1` 时加密**显式告警并降级 v1**、行为与改造前一致；
   同一环境里遇到 v2 包必须**明确报错**（而不是静默解出垃圾）。

运行（两种模式都必须通过）：
    python tests/locked_aead_test.py
    XLLY_NO_OPTIONAL=1 python tests/locked_aead_test.py
"""
import ast
import io
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from _testpath import ROOT  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xllyaead-")

import xlly_locked as L  # noqa: E402

FAILS = []
STDLIB = set(getattr(sys, "stdlib_module_names", ())) | {"__future__", "__main__"}


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail)[:300] if detail else ""))
    if not cond:
        FAILS.append(name)


def _payload() -> bytes:
    return ("hello aead 中文 " * 300).encode("utf-8")


# ── A) 模块纪律 + v2 往返 ───────────────────────────────────────────────
def t0_module_hygiene():
    print("\n[T0] 模块顶层零第三方 import（缺库机器上必须能 import）")
    path = os.path.join(ROOT, "scripts", "xlly_locked.py")
    with io.open(path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    bad = []
    for node in tree.body:                      # 只看模块顶层
        names = []
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = [node.module.split(".")[0]]
        for m in names:
            if m and m not in STDLIB and not m.startswith("xlly"):
                bad.append(m)
    check("xlly_locked.py 顶层无第三方 import", not bad, bad)


def t1_v2_roundtrip():
    backend = L.crypto_backend()
    print("\n[T1] v2 / AEAD 往返（后端：%s）"
          % (backend["aead"] or "无（降级）"))
    if not backend["aead_available"]:
        # [2026-11-06 门禁口径] 这是「可选依赖缺失」的环境降级，按
        # run_quick.py 的约定用 [skip-env]（--strict 豁免）；[skip] 只用于
        # 「测试自身没验完」。降级路径由 T3 真跑覆盖。
        print("  [skip-env] 本机 cryptography 不可用；降级路径由 T3 覆盖")
        return
    payload = _payload()
    name = "xlly-aead-test.xllypkg"
    blob = L.encrypt_bytes(payload, "pw-aead", name=name)
    fixed = len(L.MAGIC2) + 2 + L.SALT_LEN + L.NONCE_LEN
    check("magic = XLLYPKG2、版本 = 2", blob[:8] == L.MAGIC2 and blob[8] == L.VERSION)
    check("默认算法 = AES-256-GCM（优先）", blob[9] == L.CIPHER_AESGCM, blob[9])
    header, salt, nonce, cid, got_name, ct = L._parse_aead_header(blob)
    check("nonce 12 字节且非全零", len(nonce) == 12 and nonce != b"\x00" * 12)
    check("包头携带包名（AAD 元数据）", got_name == name, got_name)
    check("AAD = 完整包头（含版本/算法/包名）",
          header[:8] == L.MAGIC2 and header[8] == L.VERSION and header[9] == cid
          and len(header) == fixed + 2 + len(name))
    check("v2 往返一致", L.decrypt_bytes(blob, "pw-aead") == payload)
    d = L.info(blob)
    check("info 认作 v2", d.get("ok") and d.get("format") == "v2", d)
    check("密文里没有明文片段", b"hello aead" not in blob)

    # 显式指定 ChaCha20-Poly1305 也走得通（AEAD 算法回退路径）
    blob_c = L.encrypt_bytes(payload, "pw-aead", cipher="chacha20poly1305")
    check("cipher=chacha20poly1305 -> 算法 id=2",
          blob_c[9] == L.CIPHER_CHACHA20POLY1305, blob_c[9])
    check("ChaCha20-Poly1305 往返一致", L.decrypt_bytes(blob_c, "pw-aead") == payload)

    # 篡改：密文末字节
    bad = bytearray(blob)
    bad[-1] ^= 1
    try:
        L.decrypt_bytes(bytes(bad), "pw-aead")
        ok_ct = False
    except ValueError:
        ok_ct = True
    check("改密文一字节 -> 认证失败", ok_ct)

    # 篡改：包头里的包名（AAD 覆盖，且包名长度/偏移不变）
    bad = bytearray(blob)
    name_off = fixed + 2
    bad[name_off] ^= 1
    try:
        L.decrypt_bytes(bytes(bad), "pw-aead")
        ok_aad = False
    except ValueError:
        ok_aad = True
    check("改包头（包名）-> AAD 认证失败", ok_aad)

    # 口令错
    try:
        L.decrypt_bytes(blob, "wrong")
        ok_pw = False
    except ValueError:
        ok_pw = True
    check("口令错 -> 拒绝", ok_pw)

    # 边界长度（空 / 1 字节 / 块边界）
    ok_len = True
    for n in (0, 1, 15, 16, 17, 63, 64, 65, 4096 + 7):
        msg = bytes((i * 13 + 5) % 256 for i in range(n))
        if L.decrypt_bytes(L.encrypt_bytes(msg, "pw2"), "pw2") != msg:
            ok_len = False
            break
    check("长度扫描 0/1/15/16/17/63/64/… 往返一致", ok_len)


# ── B) v1 旧包兼容 ─────────────────────────────────────────────────────
def t2_v1_compat():
    print("\n[T2] v1 旧包兼容（服务器上已有的 .xllypkg 不能变砖）")
    payload = _payload()
    for ver, label in ((L.VER_SHAKE, "SHAKE256-XOF"), (L.VER_CHACHA, "纯 Python ChaCha20")):
        old = L._encrypt_v1(payload, "pw", ver)
        check("%s：包头仍是 XLLYPKG1 / ver=%d" % (label, ver),
              old[:8] == L.MAGIC and old[8] == ver)
        check("%s：仍能解密且内容一致" % label, L.decrypt_bytes(old, "pw") == payload)

    alias = L.encrypt_bytes(payload, "pw", cipher="chacha20")
    check("cipher=chacha20 仍产出 v1（老调用方语义不变）",
          alias[:8] == L.MAGIC and alias[8] == L.VER_CHACHA)
    check("cipher=chacha20 往返一致", L.decrypt_bytes(alias, "pw") == payload)

    # dist/ 里真实存在的旧包：只验 info（不读口令文件、不解密，避免测试依赖密钥）
    dist = os.path.join(os.path.dirname(ROOT), "dist")
    pkgs = []
    if os.path.isdir(dist):
        pkgs = [os.path.join(dist, n) for n in os.listdir(dist) if n.endswith(".xllypkg")]
    if not pkgs:
        # [2026-11-06 门禁口径] 打包产物不存在属环境条件，不是测试没写完：
        # 用 [skip-env] 让 --strict 豁免（v1 兼容本身已由本节前半段真跑覆盖）。
        print("  [skip-env] dist/ 下没有现存 .xllypkg（打包冒烟时再验真实旧包）")
        return
    pkg = min(pkgs, key=os.path.getsize)          # 最小的那个，读得快
    with io.open(pkg, "rb") as f:
        blob = f.read()
    d = L.info(blob)
    # [2026-10-28] 只要求"能读出信息且格式可识别"：dist 里现在既有 v1 也有
    # v2(AEAD) 的包，硬编码 format=="v1" 会在最小的那个恰好是 v2 时误报。
    check("dist 旧包 info 可读：%s" % os.path.basename(pkg),
          bool(d.get("ok")) and d.get("format") in ("v1", "v2"), d.get("reason"))
    check("dist 旧包版本字段可识别（1 或 2）", d.get("version") in (L.VER_CHACHA, L.VER_SHAKE),
          d.get("version"))


# ── C) 无 cryptography 降级 ────────────────────────────────────────────
_CHILD = r'''
import io, os, sys
sys.path.insert(0, %(tests)r)
sys.path.insert(0, %(scripts)r)
import xlly_locked as L

# 1) 后端必须是“不可用”
assert L.crypto_backend()["aead_available"] is False, L.crypto_backend()
assert L._dep_available("cryptography") is False

# 2) 加密显式降级为标准库 v1（SHAKE256），并仍可往返
blob = L.encrypt_bytes(b"downgrade ok", "pw")
assert blob[:8] == L.MAGIC, blob[:8]
assert blob[8] == L.VER_SHAKE, blob[8]
assert L.decrypt_bytes(blob, "pw") == b"downgrade ok"
assert L.info(blob)["format"] == "v1"

# 3) 旧 v1 包照样能解（两种子版本）
for ver in (L.VER_SHAKE, L.VER_CHACHA):
    old = L._encrypt_v1(b"legacy", "pw", ver)
    assert L.decrypt_bytes(old, "pw") == b"legacy"

# 4) v2 包在无库环境必须**明确报错**（构造合法 v2 包头即可，不需要真的用 AEAD 加密）
v2 = L._aead_header(os.urandom(L.SALT_LEN), os.urandom(L.NONCE_LEN),
                    L.CIPHER_AESGCM, "fake.xllypkg") + os.urandom(48)
try:
    L.decrypt_bytes(v2, "pw")
except ValueError as e:
    assert "cryptography" in str(e), str(e)
else:
    raise AssertionError("v2 包在无 cryptography 环境不该解密成功")

print("DOWNGRADE_OK")
'''


def t3_downgrade():
    print("\n[T3] 无 cryptography 降级（XLLY_NO_OPTIONAL=1，子进程实测）")
    env = dict(os.environ)
    env["XLLY_NO_OPTIONAL"] = "1"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    code = _CHILD % {"tests": os.path.join(ROOT, "tests"),
                     "scripts": os.path.join(ROOT, "scripts")}
    try:
        p = subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           env=env, timeout=300)
    except Exception as e:                                  # noqa: BLE001
        check("降级子进程可跑", False, "%s: %s" % (type(e).__name__, e))
        return
    out, err = p.stdout or "", p.stderr or ""
    check("降级子进程退出 0 且输出 DOWNGRADE_OK",
          p.returncode == 0 and "DOWNGRADE_OK" in out,
          (out[-300:] + err[-300:]))
    check("降级时加密自动退回 v1 / SHAKE256（子进程内断言）",
          "DOWNGRADE_OK" in out)
    check("降级告警对用户可见（stderr 含“加密降级”与“cryptography”）",
          "加密降级" in err and "cryptography" in err, err[-400:])
    check("告警给出升级路径（pip install cryptography）",
          "pip install cryptography" in err, err[-400:])


if __name__ == "__main__":
    backend = L.crypto_backend()
    print("=" * 62)
    print("xllypkg v2（AEAD）/ v1 兼容 / 降级 —— 本机后端：%s"
          % (("cryptography / %s" % backend["aead"]) if backend["aead_available"]
             else "标准库（v1）"))
    print("=" * 62)
    t0_module_hygiene()
    t1_v2_roundtrip()
    t2_v1_compat()
    t3_downgrade()
    print("\n" + "=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("xllypkg AEAD / v1 兼容 / 降级测试全部通过")
    sys.exit(0)
