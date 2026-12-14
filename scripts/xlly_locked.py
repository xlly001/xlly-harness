#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""加密封包：**包里没有明文代码，服务器上也能跑起来**。

主人原话：「打包 ubuntu 版的 xlly 上去，要加密一个包，不能把明文代码传上去，
但是要让 agent 能运行」。

两种包格式（解密端两种都认）：

    v2（新，当前默认）：AEAD —— cryptography 的 AES-256-GCM（优先）或 ChaCha20-Poly1305
        明文文件树 --tar.gz--> AEAD 加密 --> 一个 .xllypkg
        密钥 = scrypt(口令, salt, n=2^14)；nonce 每次随机；AAD = 完整包头（含版本与包名）。
        认证不通过就**直接拒**，不会解出半截垃圾去执行。
        本机没有 cryptography 时：**显式告警**并降级到 v1（行为与改造前一致）。

    v1（旧，仍可解）：标准库自研流密码 + HMAC-SHA256（先 MAC 后加密）
        明文文件树 --tar.gz--> SHAKE256-XOF keystream（或更老的纯 Python ChaCha20）
        完整性 = HMAC-SHA256：改一个字节也解不开。
        这条路径纯标准库，服务器上 python3.10 零三方库也能解。

去自研轮子的原则：**有成熟实现就用成熟实现，没有就明确降级且说出来**（见
`xlly_harness/optional_deps.py`）。第三方库只在函数体内 import，模块顶层保持零依赖。

服务器侧只需要两个**不含工程代码**的文件：
    xlly_locked.py   本文件（只有加解密 + 解到内存 + 起进程，没有业务代码）
    xlly-locked.sh   两行包装（读口令 -> 调上面这个）

解出来的明文**只进内存**：默认解到 `/dev/shm/xlly-<指纹>/`（tmpfs，不落盘），进程退出即消失。

诚实的边界（写在文档里也一样）：
  · 这挡的是**传输过程**与**落盘的静态文件**（scp/快照/误提交/同机其他用户翻文件）；
  · **不挡**拿到 root 的人：root 能读内存、能改解锁脚本、能抓运行时进程；
  · 所以口令别和包一起传；要长期跑就用 root-only 的口令文件（600）或 systemd 的
    EnvironmentFile，别写进命令行参数（会进 shell history 与 ps）。
  · v2 AEAD 需要**解密端也有 cryptography**。云主机没有它时，要么 `pip install
    cryptography`，要么打包时用 `--cipher chacha20` 走旧格式（纯标准库可解）。

用法（本文件一个顶两个角色）：

    # 打包端（本机/任何有明文的地方）
    python3 xlly_locked.py pack  --src <目录> --out xlly.xllypkg --pass '口令'
    # 解锁端（服务器上，本文件+包 就是全部）
    python3 xlly_locked.py info  xlly.xllypkg
    python3 xlly_locked.py unlock xlly.xllypkg --dest /dev/shm/xlly-live --pass '口令'
    python3 xlly_locked.py run    xlly.xllypkg --dest /dev/shm/xlly-live \
            --pass '口令' -- python3 -m xlly_harness.boot.bootstrap
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time

# ── 包格式常量 ──────────────────────────────────────────────────────────
# v2（当前默认）字节布局，全部多字节整数为小端：
#   [8]  magic = b"XLLYPKG2"
#   [1]  version = 2
#   [1]  cipher id（1=AES-256-GCM，2=ChaCha20-Poly1305）
#   [16] salt（scrypt 用）
#   [12] nonce（AEAD 每次随机）
#   [2]  包名长度（utf-8 字节数）
#   [n]  包名（utf-8；作为 AAD 的一部分，改名/换包都会被认证失败拒绝）
#   [..] 密文 || 16 字节认证标签
#   AAD = 从 magic 到包名末尾的全部头部字节 —— 解密端自己就能重建，不需要外部参数。
# v1（旧，仍可解）字节布局：
#   [8]  magic = b"XLLYPKG1"
#   [1]  version（1=ChaCha20，2=SHAKE256-XOF）
#   [16] salt ｜ [12] nonce ｜ [32] HMAC-SHA256 ｜ 密文
MAGIC = b"XLLYPKG1"          # v1 格式族（旧包，必须保持可解）
MAGIC2 = b"XLLYPKG2"         # v2 格式族（AEAD）
VERSION = 2                  # v2 版本号（写进 MAGIC2 包头）
VER_CHACHA = 1               # v1：纯 Python ChaCha20（更老）
VER_SHAKE = 2                # v1：SHAKE256-XOF keystream（改造前的默认）
CIPHER_AESGCM = 1            # v2 算法 id：AES-256-GCM（优先）
CIPHER_CHACHA20POLY1305 = 2  # v2 算法 id：ChaCha20-Poly1305（回退）
SALT_LEN = 16
NONCE_LEN = 12
MAC_LEN = 32
TAG_LEN = 16
MAX_NAME = 0xFFFF
SCRYPT_N = 1 << 14          # 2^14（≈16MB 内存：默认 OpenSSL 上限 32MB，2^15 会直接报
SCRYPT_R = 8                #        "memory limit exceeded" —— 实测踩过，别再调大）
SCRYPT_P = 1
SCRYPT_MAXMEM = 64 * 1024 * 1024
CHUNK = 1 << 16
SHAKE_BLOCK = 1 << 16


# ── ChaCha20（RFC 8439）—— 纯 Python，标准库里没有 AES/ChaCha，所以自己实现 ──
def _rotl(v: int, n: int) -> int:
    return ((v << n) & 0xFFFFFFFF) | (v >> (32 - n))


def _qr(x, a, b, c, d):
    """ChaCha20 的 quarter round（原地改 x）。"""
    x[a] = (x[a] + x[b]) & 0xFFFFFFFF
    x[d] = _rotl(x[d] ^ x[a], 16)
    x[c] = (x[c] + x[d]) & 0xFFFFFFFF
    x[b] = _rotl(x[b] ^ x[c], 12)
    x[a] = (x[a] + x[b]) & 0xFFFFFFFF
    x[d] = _rotl(x[d] ^ x[a], 8)
    x[c] = (x[c] + x[d]) & 0xFFFFFFFF
    x[b] = _rotl(x[b] ^ x[c], 7)


def _block(key: bytes, counter: int, nonce: bytes) -> bytes:
    """生成一个 64 字节的 keystream 块。

    [2026-10-11 提速] 原来每轮调 8 次 `_qr()`：一个块 80 次函数调用，13.7MB 的包
    在 2 核云主机上要 30 多秒。把 quarter round **内联展开**（去掉函数调用开销）后
    实测快 ~1.6 倍；`_qr` 留着（给自检/可读性用），但热路径不再走它。
    """
    st = list(struct.unpack("<4I", b"expand 32-byte k"))
    st += list(struct.unpack("<8I", key))
    st += [counter & 0xFFFFFFFF] + list(struct.unpack("<3I", nonce))
    x = list(st)
    m = 0xFFFFFFFF
    for _ in range(10):                      # 20 轮 = 10 次 double-round
        # ── 列轮 ──
        a, b, c, d = x[0], x[4], x[8], x[12]
        a = (a + b) & m; d ^= a; d = ((d << 16) & m) | (d >> 16)
        c = (c + d) & m; b ^= c; b = ((b << 12) & m) | (b >> 20)
        a = (a + b) & m; d ^= a; d = ((d << 8) & m) | (d >> 24)
        c = (c + d) & m; b ^= c; b = ((b << 7) & m) | (b >> 25)
        x[0], x[4], x[8], x[12] = a, b, c, d
        a, b, c, d = x[1], x[5], x[9], x[13]
        a = (a + b) & m; d ^= a; d = ((d << 16) & m) | (d >> 16)
        c = (c + d) & m; b ^= c; b = ((b << 12) & m) | (b >> 20)
        a = (a + b) & m; d ^= a; d = ((d << 8) & m) | (d >> 24)
        c = (c + d) & m; b ^= c; b = ((b << 7) & m) | (b >> 25)
        x[1], x[5], x[9], x[13] = a, b, c, d
        a, b, c, d = x[2], x[6], x[10], x[14]
        a = (a + b) & m; d ^= a; d = ((d << 16) & m) | (d >> 16)
        c = (c + d) & m; b ^= c; b = ((b << 12) & m) | (b >> 20)
        a = (a + b) & m; d ^= a; d = ((d << 8) & m) | (d >> 24)
        c = (c + d) & m; b ^= c; b = ((b << 7) & m) | (b >> 25)
        x[2], x[6], x[10], x[14] = a, b, c, d
        a, b, c, d = x[3], x[7], x[11], x[15]
        a = (a + b) & m; d ^= a; d = ((d << 16) & m) | (d >> 16)
        c = (c + d) & m; b ^= c; b = ((b << 12) & m) | (b >> 20)
        a = (a + b) & m; d ^= a; d = ((d << 8) & m) | (d >> 24)
        c = (c + d) & m; b ^= c; b = ((b << 7) & m) | (b >> 25)
        x[3], x[7], x[11], x[15] = a, b, c, d
        # ── 对角轮 ──
        a, b, c, d = x[0], x[5], x[10], x[15]
        a = (a + b) & m; d ^= a; d = ((d << 16) & m) | (d >> 16)
        c = (c + d) & m; b ^= c; b = ((b << 12) & m) | (b >> 20)
        a = (a + b) & m; d ^= a; d = ((d << 8) & m) | (d >> 24)
        c = (c + d) & m; b ^= c; b = ((b << 7) & m) | (b >> 25)
        x[0], x[5], x[10], x[15] = a, b, c, d
        a, b, c, d = x[1], x[6], x[11], x[12]
        a = (a + b) & m; d ^= a; d = ((d << 16) & m) | (d >> 16)
        c = (c + d) & m; b ^= c; b = ((b << 12) & m) | (b >> 20)
        a = (a + b) & m; d ^= a; d = ((d << 8) & m) | (d >> 24)
        c = (c + d) & m; b ^= c; b = ((b << 7) & m) | (b >> 25)
        x[1], x[6], x[11], x[12] = a, b, c, d
        a, b, c, d = x[2], x[7], x[8], x[13]
        a = (a + b) & m; d ^= a; d = ((d << 16) & m) | (d >> 16)
        c = (c + d) & m; b ^= c; b = ((b << 12) & m) | (b >> 20)
        a = (a + b) & m; d ^= a; d = ((d << 8) & m) | (d >> 24)
        c = (c + d) & m; b ^= c; b = ((b << 7) & m) | (b >> 25)
        x[2], x[7], x[8], x[13] = a, b, c, d
        a, b, c, d = x[3], x[4], x[9], x[14]
        a = (a + b) & m; d ^= a; d = ((d << 16) & m) | (d >> 16)
        c = (c + d) & m; b ^= c; b = ((b << 12) & m) | (b >> 20)
        a = (a + b) & m; d ^= a; d = ((d << 8) & m) | (d >> 24)
        c = (c + d) & m; b ^= c; b = ((b << 7) & m) | (b >> 25)
        x[3], x[4], x[9], x[14] = a, b, c, d
    out = [(x[i] + st[i]) & m for i in range(16)]
    return struct.pack("<16I", *out)


def chacha20(key: bytes, nonce: bytes, data: bytes, counter: int = 1) -> bytes:
    """ChaCha20 流加密（等价于解密）。纯 Python，但按 **整块大整数异或** 走：
    逐个字节循环在 13MB 上要一分钟（实测 52s），改成 int 异或后快一个量级。"""
    n = len(data)
    out = bytearray(n)
    blk = 0
    for off in range(0, n, 64):
        ks = _block(key, counter + blk, nonce)
        blk += 1
        chunk = data[off:off + 64]
        # 注意：末块可能不满 64 字节，keystream 必须**同长截断**，否则整块异或会溢出
        # （实测踩过：12 字节的明文直接 OverflowError —— 靠自检里的长度扫描抓出来）
        k = int.from_bytes(ks[:len(chunk)], "little")
        d = int.from_bytes(chunk, "little")
        out[off:off + len(chunk)] = (k ^ d).to_bytes(len(chunk), "little")
    return bytes(out)


def _kdf(passphrase: str, salt: bytes) -> tuple:
    """口令 -> (enc_key, mac_key)。scrypt 抗暴力，成本参数写死在这里（可审）。"""
    raw = hashlib.scrypt(str(passphrase).encode("utf-8"), salt=salt,
                         n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=64,
                         maxmem=SCRYPT_MAXMEM)
    return raw[:32], raw[32:]


# ── 可选依赖探测（统一走 xlly_harness/optional_deps.py）─────────────────
# 为什么还要一个本地兜底：本文件会被**单独复制**到服务器（dist/xlly_locked.py），
# 那时 `xlly_harness` 还锁在包里、不在 sys.path 上。所以：
#   仓库内 -> 用 optional_deps.available/explain（全仓唯一口径）；
#   独立运行 -> 用等价的极小实现（同样认 XLLY_NO_OPTIONAL），保证解密器能单文件跑。
def _optional_deps():
    """返回 optional_deps 模块；独立解密器场景返回 None。"""
    try:
        from xlly_harness import optional_deps as od      # 不是第三方库，但放在函数体里
        return od
    except Exception:                                  # noqa: BLE001 - 独立运行时会 ImportError
        return None


def _dep_disabled() -> bool:
    od = _optional_deps()
    if od is not None:
        return od.disabled()
    return os.environ.get("XLLY_NO_OPTIONAL", "").strip() not in ("", "0", "false", "False")


def _dep_available(name: str) -> bool:
    """该可选依赖此刻可用吗（尊重 XLLY_NO_OPTIONAL=1 的强制关闭）。"""
    od = _optional_deps()
    if od is not None:
        return od.available(name)
    if _dep_disabled():
        return False
    import importlib.util
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:                                  # noqa: BLE001
        return False


def _dep_explain(name: str) -> str:
    """一行人类可读的状态（doctor / 告警文案同源）。"""
    od = _optional_deps()
    if od is not None:
        return od.explain(name)
    if _dep_disabled():
        return "%s 不可用 → 被 XLLY_NO_OPTIONAL=1 强制关闭" % name
    if not _dep_available(name):
        return "%s 不可用 → 未安装" % name
    return "%s 可用" % name


# ── v2 AEAD 后端：有 cryptography 就用成熟 AEAD，没有就明确降级 ─────────
_AEAD_NAMES = {CIPHER_AESGCM: "AES-256-GCM",
               CIPHER_CHACHA20POLY1305: "ChaCha20-Poly1305"}
_FALLBACK_WARNED = [False]


def _aead_import(cipher_id: int):
    """按算法 id 取 AEAD 类。**第三方库只在函数体内 import**（模块顶层必须零依赖）。"""
    if cipher_id == CIPHER_AESGCM:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        return AESGCM
    if cipher_id == CIPHER_CHACHA20POLY1305:
        from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
        return ChaCha20Poly1305
    raise ValueError("未知 AEAD 算法 id：%r" % (cipher_id,))


def _aead_pick(prefer: str = "") -> int:
    """选一个本机可用的 AEAD 算法 id：优先 AES-256-GCM，回退 ChaCha20-Poly1305。

    都不可用返回 0（调用方按“缺库”处理：加密降级 v1，解密明确报错）。
    """
    if not _dep_available("cryptography"):
        return 0
    order = [CIPHER_AESGCM, CIPHER_CHACHA20POLY1305]
    if "chacha" in str(prefer or "").lower():
        order.reverse()
    for cid in order:
        try:
            _aead_import(cid)                      # 能 import 才算可用
            return cid
        except Exception:                          # noqa: BLE001 - 老版本 cryptography 可能缺算法
            continue
    return 0


def crypto_backend() -> dict:
    """当前加密后端快照（info / selftest / doctor 用；不打印、不写盘）。"""
    cid = _aead_pick()
    return {
        "aead_available": bool(cid),
        "aead": _AEAD_NAMES.get(cid, ""),
        "cipher_id": cid,
        "new_format": bool(cid),
        "explain": _dep_explain("cryptography"),
        "disabled": _dep_disabled(),
    }


def fallback_warning() -> str:
    """缺 cryptography 时的**用户可见**降级提示（文案固定，测试/汇报按它核对）。"""
    return (
        "[!!] 加密降级：cryptography 不可用 → 本次用旧格式 v1"
        "（SHAKE256-XOF + HMAC-SHA256，纯标准库）\n"
        "     · 原因：%s\n"
        "     · 影响：强度弱于 v2/AEAD，但包仍可解（v1 向后兼容），行为与改造前一致\n"
        "     · 升级：pip install cryptography（下次打包自动用 v2 / AES-256-GCM）"
        % _dep_explain("cryptography"))


def _warn_fallback(stream=None) -> None:
    """降级告警：每个进程只喊一次，别刷屏。"""
    if _FALLBACK_WARNED[0]:
        return
    _FALLBACK_WARNED[0] = True
    print(fallback_warning(), file=stream or sys.stderr)


# ── v2 包头（v2 = magic|ver|cipher|salt|nonce|namelen|name|ct||tag）──────
def _aead_header(salt: bytes, nonce: bytes, cipher_id: int, name: str = "") -> bytes:
    nb = str(name or "").encode("utf-8")
    if len(nb) > MAX_NAME:
        raise ValueError("包名太长（%d 字节 > %d）" % (len(nb), MAX_NAME))
    return (MAGIC2 + bytes([VERSION, cipher_id]) + salt + nonce
            + struct.pack("<H", len(nb)) + nb)


def _parse_aead_header(blob: bytes) -> tuple:
    """拆 v2 包头 -> (header, salt, nonce, cipher_id, name, ciphertext)。

    header 就是 AAD 本身：解密端**不需要外部参数**重建 AAD，因此包改名不影响解密
    （包名是认证过的元数据，不是文件系统里那一份）。
    """
    fixed = len(MAGIC2) + 2 + SALT_LEN + NONCE_LEN + 2
    if len(blob) < fixed + TAG_LEN:
        raise ValueError("文件太短，不是 v2 .xllypkg")
    ver = blob[len(MAGIC2)]
    if ver != VERSION:
        raise ValueError("v2 包版本不支持：%d（本程序支持 %d）" % (ver, VERSION))
    cipher_id = blob[len(MAGIC2) + 1]
    if cipher_id not in _AEAD_NAMES:
        raise ValueError("v2 包算法不支持：id=%d" % cipher_id)
    p = len(MAGIC2) + 2
    salt = blob[p:p + SALT_LEN]
    nonce = blob[p + SALT_LEN:p + SALT_LEN + NONCE_LEN]
    q = p + SALT_LEN + NONCE_LEN
    nlen = struct.unpack("<H", blob[q:q + 2])[0]
    q += 2
    if q + nlen + TAG_LEN > len(blob):
        raise ValueError("v2 包头损坏（包名长度越界）")
    name = blob[q:q + nlen].decode("utf-8", "replace")
    return blob[:q + nlen], salt, nonce, cipher_id, name, blob[q + nlen:]


# ── v1 的 keystream：SHAKE256-XOF（C 实现，快到不用等）──────────────
# 为什么用它：纯 Python 的 ChaCha20 只有 ~1 MiB/s（2 核云主机实测 13.7 MiB 要 30 多秒），
# 用户直接说"启动太慢"。SHAKE256 是标准库里的 **C 实现 XOF**，用它当 keystream 生成器
# （输入 = enc_key || nonce || 块号），实测快三个数量级。
#
# 诚实的边界：这是**我们自己的组合**（XOF 当流密码），不是 AEAD。它保住的：随机
# salt/nonce + scrypt 口令派生 + **先 MAC 后加密**的 HMAC-SHA256 完整性（改一字节都
# 解不开）。v2 起已改走 cryptography 的 AEAD；这条路径保留给「没有三方库」的机器
# 与历史旧包（格式不变、逐字节兼容）。
def _keystream_shake(key: bytes, nonce: bytes, n: int) -> bytes:
    import hashlib as _h
    head = key + nonce
    out = bytearray()
    ctr = 0
    while len(out) < n:
        out += _h.shake_256(head + ctr.to_bytes(8, "little")).digest(SHAKE_BLOCK)
        ctr += 1
    return bytes(out[:n])


def _xor_bytes(data: bytes, ks: bytes) -> bytes:
    """整块按大整数异或（比逐字节循环快一个量级）。"""
    if not data:
        return b""
    return (int.from_bytes(data, "little")
            ^ int.from_bytes(ks[:len(data)], "little")).to_bytes(len(data), "little")


def _crypt_v2(data: bytes, key: bytes, nonce: bytes) -> bytes:
    return _xor_bytes(data, _keystream_shake(key, nonce, len(data)))


def _crypt(data: bytes, key: bytes, nonce: bytes, ver: int) -> bytes:
    if ver == VER_SHAKE:
        return _crypt_v2(data, key, nonce)
    return chacha20(key, nonce, data)


def _header(salt: bytes, nonce: bytes, ver: int) -> bytes:
    """v1 包头（旧格式）：magic|ver|salt|nonce。"""
    return MAGIC + bytes([ver]) + salt + nonce


# ── v1（旧格式）加解密：仍是标准库自研流密码 + HMAC-SHA256 ──────────────
def _encrypt_v1(plain: bytes, passphrase: str, ver: int) -> bytes:
    """按旧格式（MAGIC1）加密。ver=2 SHAKE256-XOF（改造前默认）｜ver=1 纯 Python ChaCha20。"""
    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    enc_key, mac_key = _kdf(passphrase, salt)
    head = _header(salt, nonce, ver)
    ct = _crypt(plain, enc_key, nonce, ver)
    mac = hmac.new(mac_key, head + ct, hashlib.sha256).digest()
    return head + mac + ct


def _decrypt_v1(blob: bytes, passphrase: str) -> bytes:
    if len(blob) < len(MAGIC) + 1 + SALT_LEN + NONCE_LEN + MAC_LEN:
        raise ValueError("文件太短，不是 .xllypkg")
    if blob[:len(MAGIC)] != MAGIC:
        raise ValueError("魔数不对（这不是 .xllypkg 文件）")
    ver = blob[len(MAGIC)]
    if ver not in (VER_CHACHA, VER_SHAKE):
        raise ValueError("版本不支持：%d" % ver)
    p = len(MAGIC) + 1
    salt = blob[p:p + SALT_LEN]
    nonce = blob[p + SALT_LEN:p + SALT_LEN + NONCE_LEN]
    mac = blob[p + SALT_LEN + NONCE_LEN:p + SALT_LEN + NONCE_LEN + MAC_LEN]
    ct = blob[p + SALT_LEN + NONCE_LEN + MAC_LEN:]
    enc_key, mac_key = _kdf(passphrase, salt)
    want = hmac.new(mac_key, _header(salt, nonce, ver) + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(want, mac):
        raise ValueError("口令不对或文件被动过（HMAC 不匹配）")
    return _crypt(ct, enc_key, nonce, ver)


# cipher 参数别名：旧调用方一直传 "shake"；现在它表示“优先 v2/AEAD”。
#   "shake"/"auto"/"aead"/"v2"/"aesgcm"/"gcm"           -> v2 AEAD（AES-256-GCM 优先）
#   "chacha20poly1305"/"chacha20-poly1305"               -> v2 AEAD 指定 ChaCha20-Poly1305
#   "chacha20"/"v1"/"legacy"                            -> v1 旧格式（纯标准库，慢）
_CIPHER_ALIASES = {
    "shake", "auto", "aead", "v2", "aes", "aesgcm", "aes-gcm", "aes-256-gcm", "gcm",
    "chacha20poly1305", "chacha20-poly1305", "legacy-chacha20-poly1305",
}
_LEGACY_ALIASES = {"chacha20", "v1", "legacy", "v1-chacha20", "old"}


def encrypt_bytes(plain: bytes, passphrase: str, cipher: str = "shake",
                  name: str = "") -> bytes:
    """返回 .xllypkg 文件内容。

    * 默认（`cipher="shake"`）走 **v2 / AEAD**：cryptography 可用时用 AES-256-GCM
      （不可用时回退 ChaCha20-Poly1305）；**没有 cryptography 则显式告警并降级 v1**
      （SHAKE256-XOF + HMAC-SHA256，与改造前完全一致）。
    * `cipher="chacha20"` 显式要求 v1 旧格式（纯标准库，慢；只为兼容/兜底）。
    * `name` 是写进包头并参与 AAD 的包名（只是元数据，解密端从包头读取，
      包改名不影响解密；但换名/改包头会被认证失败拒绝）。
    """
    c = str(cipher or "shake").strip().lower()
    if c in _LEGACY_ALIASES:
        return _encrypt_v1(plain, passphrase, VER_CHACHA)
    if c not in _CIPHER_ALIASES:
        raise ValueError("未知 cipher：%r（可用：shake/aead/aesgcm/chacha20poly1305/chacha20）"
                         % (cipher,))
    cipher_id = _aead_pick(c)
    if not cipher_id:
        _warn_fallback()
        return _encrypt_v1(plain, passphrase, VER_SHAKE)
    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    enc_key, _mac_key = _kdf(passphrase, salt)
    header = _aead_header(salt, nonce, cipher_id, name)
    ct = _aead_import(cipher_id)(enc_key).encrypt(nonce, plain, header)
    return header + ct


def _decrypt_aead(blob: bytes, passphrase: str) -> bytes:
    header, salt, nonce, cipher_id, _name, ct = _parse_aead_header(blob)
    if not _dep_available("cryptography"):
        raise ValueError(
            "这个包是 v2（AEAD）格式，但本机没有 cryptography 库，解不开。\n"
            "      装上即可：pip install cryptography\n"
            "      或用打包端重新打成旧格式：--cipher chacha20（纯标准库，慢）\n"
            "      原因：%s" % _dep_explain("cryptography"))
    enc_key, _mac_key = _kdf(passphrase, salt)
    alg = _aead_import(cipher_id)
    try:
        return alg(enc_key).decrypt(nonce, ct, header)
    except Exception as e:                             # noqa: BLE001
        from cryptography.exceptions import InvalidTag  # 第三方库只在函数体内 import
        if isinstance(e, InvalidTag):
            raise ValueError("口令不对或文件被动过（AEAD 认证失败）") from None
        raise


def decrypt_bytes(blob: bytes, passphrase: str) -> bytes:
    """解密；口令错/被改过一律抛 ValueError（**绝不返回半截垃圾**）。

    先认 v2（magic XLLYPKG2 / AEAD），再回落 v1（magic XLLYPKG1 / SHAKE256 或 ChaCha20）。
    """
    if blob[:len(MAGIC2)] == MAGIC2:
        return _decrypt_aead(blob, passphrase)
    return _decrypt_v1(blob, passphrase)


def info(blob: bytes) -> dict:
    """只看头部（不解密）：给服务器上确认包对不对用。v1/v2 都认。"""
    if blob[:len(MAGIC2)] == MAGIC2:
        try:
            header, salt, nonce, cipher_id, name, ct = _parse_aead_header(blob)
        except ValueError as e:
            return {"ok": False, "reason": str(e)}
        return {
            "ok": True, "format": "v2", "version": VERSION,
            "cipher_id": cipher_id,
            "cipher": "AEAD / %s（AAD = 包头+包名，认证不通过直接拒）"
                      % _AEAD_NAMES.get(cipher_id, "未知算法#%d" % cipher_id),
            "salt": salt.hex(), "nonce": nonce.hex(), "name": name,
            "ct_len": len(blob) - len(header),
            "kdf": "scrypt n=%d r=%d p=%d" % (SCRYPT_N, SCRYPT_R, SCRYPT_P),
            "aead_available": bool(_aead_pick()),
        }
    if blob[:len(MAGIC)] != MAGIC:
        return {"ok": False, "reason": "不是 .xllypkg"}
    p = len(MAGIC) + 1
    if len(blob) < p + SALT_LEN + NONCE_LEN + MAC_LEN:
        return {"ok": False, "reason": "文件太短，不是 .xllypkg"}
    ver = blob[len(MAGIC)]
    return {"ok": True, "format": "v1", "version": ver,
            "salt": blob[p:p + SALT_LEN].hex(),
            "nonce": blob[p + SALT_LEN:p + SALT_LEN + NONCE_LEN].hex(),
            "ct_len": len(blob) - (p + SALT_LEN + NONCE_LEN + MAC_LEN),
            "kdf": "scrypt n=%d r=%d p=%d" % (SCRYPT_N, SCRYPT_R, SCRYPT_P),
            "cipher": ("SHAKE256-XOF keystream（C 实现，快）"
                       if ver == VER_SHAKE else "ChaCha20（纯 Python，慢）")
                      + " + HMAC-SHA256（先 MAC 后加密）"}


# ── 目录 <-> 字节 ────────────────────────────────────────────
def tar_bytes(src: str, exclude_names=(), name_root: str = ".") -> bytes:
    """把目录打成 tar.gz 字节（确定性：排序 + 固定 mtime，方便比对）。"""
    import io

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.GNU_FORMAT) as tf:
        for root, dirs, files in os.walk(src):
            dirs.sort()
            files.sort()
            rel_root = os.path.relpath(root, src)
            if rel_root == ".":
                rel_root = ""
            if any(part in exclude_names for part in rel_root.split(os.sep) if part):
                dirs[:] = []
                continue
            dirs[:] = [d for d in dirs if d not in exclude_names
                       and not d.endswith(".bak")
                       and not (d.startswith(".git") and d != ".github")]
            for fn in files:
                if fn in exclude_names or fn.endswith((".pyc", ".pyo")):
                    continue
                full = os.path.join(root, fn)
                rel = os.path.join(rel_root, fn) if rel_root else fn
                try:
                    ti = tf.gettarinfo(full, arcname=os.path.join(name_root, rel))
                    ti.mtime = 0
                    ti.uid = ti.gid = 0
                    ti.uname = ti.gname = ""
                    with open(full, "rb") as f:
                        tf.addfile(ti, f)
                except OSError:
                    continue
    return buf.getvalue()


def unpack_bytes(blob: bytes, dest: str, overwrite: bool = True) -> str:
    """解 tar.gz 字节到目录。返回目标目录。"""
    import io

    if overwrite and os.path.isdir(dest):
        shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tf:
        _safe_extract(tf, dest)
    return dest


def _safe_extract(tf, dest):
    """防目录穿越（tar 里带 ../ 的成员一律拒）。"""
    base = os.path.abspath(dest)
    for m in tf.getmembers():
        p = os.path.abspath(os.path.join(dest, m.name))
        if not p.startswith(base + os.sep) and p != base:
            raise ValueError("包里有越界路径：%s" % m.name)
    try:                                     # 3.12+ 有 filter；3.10 没有 -> 退回老写法
        tf.extractall(dest, filter="data")
    except TypeError:
        tf.extractall(dest)


# ── 口令来源：环境变量 > 文件 > 交互输入（不鼓励写命令行）────────
def read_passphrase(arg: str = "", passfile: str = "") -> str:
    if arg:
        return arg
    env = os.environ.get("XLLY_KEY") or os.environ.get("XLLY_PACK_KEY") or ""
    if env:
        return env
    if passfile:
        with open(passfile, "r", encoding="utf-8") as f:
            return f.read().strip()
    if sys.stdin is not None and getattr(sys.stdin, "isatty", lambda: False)():
        return getpass.getpass("包口令> ")
    raise SystemExit("[xx] 没给口令：用 XLLY_KEY 环境变量、--pass-file，或交互输入")


def _fingerprint(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()[:12]


def _write_atomic(path: str, data: bytes, mode: int = 0o600):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d or ".", prefix=".xllypkg-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def cmd_pack(a) -> int:
    src = os.path.abspath(a.src)
    if not os.path.isdir(src):
        print("[xx] 源目录不存在：%s" % src)
        return 1
    t0 = time.time()
    raw = tar_bytes(src, exclude_names=set(a.exclude or ()), name_root=a.name_root)
    pw = read_passphrase(a.password, a.pass_file)
    # 包名写进包头并参与 AAD（认证元数据，不是文件系统里那份）
    blob = encrypt_bytes(raw, pw, cipher=a.cipher, name=os.path.basename(a.out))
    _write_atomic(a.out, blob, 0o600)
    head = info(blob)
    print("[ok] 已加密：%s" % a.out)
    print("     明文 %s（tar.gz）-> 密文 %s（%.1f MiB，%.1fs）"
          % (_human(len(raw)), _human(len(blob)), len(blob) / 1048576, time.time() - t0))
    print("     指纹 %s ｜ 格式 %s ｜ %s"
          % (_fingerprint(blob), head.get("format", "?"), head["cipher"]))
    if head.get("format") == "v2":
        print("     解密端也需要 cryptography；云主机没有就先 `pip install cryptography`，")
        print("     或改用旧格式重打：--cipher chacha20（纯标准库可解，慢）")
    elif crypto_backend()["aead_available"]:
        print("     [旧格式] 显式选择 v1（标准库可解；本机其实可用 cryptography）")
    else:
        print("     [降级] 本机没有 cryptography → 旧格式 v1（标准库可解；详情见上方告警）")
    print("     口令：**只在你脑子里**（或 root-only 文件），别和这个包一起传")
    return 0


def cmd_info(a) -> int:
    with open(a.pkg, "rb") as f:
        blob = f.read()
    d = info(blob)
    if not d.get("ok"):
        print("[xx] %s" % d.get("reason"))
        return 1
    print("包：%s" % a.pkg)
    print("  格式 %s（版本 %s）｜ 密文 %s ｜ 指纹 %s"
          % (d.get("format", "?"), d["version"], _human(d["ct_len"]),
             _fingerprint(blob)))
    print("  KDF %s ｜ 加密 %s" % (d["kdf"], d["cipher"]))
    if d.get("format") == "v1":
        print("  旧格式（v1）：仍可解；新打包装了 cryptography 会自动用 v2/AEAD")
    else:
        print("  本机 AEAD 后端：%s" % ("可用（cryptography）" if d.get("aead_available")
                                        else "不可用（解密需要 cryptography）"))
    return 0


def cmd_backend(a) -> int:
    """打印当前加密后端（`xlly doctor`/排障用；缺库时给可见原因）。"""
    b = crypto_backend()
    print("加密后端：%s" % ("cryptography（v2 / %s）" % b["aead"] if b["aead_available"]
                           else "标准库兜底（v1 / SHAKE256 + HMAC）"))
    print("  %s" % b["explain"])
    if not b["aead_available"]:
        print(fallback_warning())
        print("  （解密 v2 包需要 cryptography；v1 包两种环境都能解）")
    return 0


def cmd_unlock(a) -> int:
    with open(a.pkg, "rb") as f:
        blob = f.read()
    pw = read_passphrase(a.password, a.pass_file)
    t0 = time.time()
    try:
        raw = decrypt_bytes(blob, pw)
    except ValueError as e:
        print("[xx] %s" % e)
        return 2
    dest = a.dest or os.path.join("/dev/shm" if os.path.isdir("/dev/shm") else tempfile.gettempdir(),
                                  "xlly-%s" % _fingerprint(blob))
    unpack_bytes(raw, dest, overwrite=not a.keep)
    print("[ok] 已解到 %s（%d 个成员，%.1fs）" % (dest, len(os.listdir(dest)),
                                                time.time() - t0))
    print("     明文只在这里：%s（tmpfs 重启即消失）" % dest)
    return 0


def cmd_run(a) -> int:
    """解到内存目录 -> 在那里起指定命令 -> 退出时擦掉明文目录。"""
    with open(a.pkg, "rb") as f:
        blob = f.read()
    pw = read_passphrase(a.password, a.pass_file)
    dest = a.dest or os.path.join("/dev/shm" if os.path.isdir("/dev/shm") else tempfile.gettempdir(),
                                  "xlly-%s" % _fingerprint(blob))
    try:
        raw = decrypt_bytes(blob, pw)
    except ValueError as e:
        print("[xx] %s" % e)
        return 2
    unpack_bytes(raw, dest, overwrite=True)
    cmd = list(a.cmd or [])
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        cmd = [sys.executable, "-m", "xlly_harness.boot.bootstrap"]
    here = os.getcwd()
    env = dict(os.environ)
    env["PYTHONPATH"] = dest + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONUTF8"] = "1"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env["XLLY_UNLOCKED"] = "1"                # 让程序知道自己跑在内存副本里
    code = 1
    try:
        os.chdir(dest)
        print("[..] 在内存目录里跑：%s" % " ".join(str(c) for c in cmd))
        code = subprocess.call([str(c) for c in cmd], cwd=dest, env=env)
    except KeyboardInterrupt:
        code = 130
    finally:
        os.chdir(here)
        if a.wipe:
            shutil.rmtree(dest, ignore_errors=True)
            print("[ok] 已擦掉内存里的明文：%s" % dest)
    return int(code)


def _human(n: int) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return "%.1f %s" % (n, unit)
        n /= 1024.0
    return "%.1f GiB" % n


def selftest() -> int:
    """密码学自检：ChaCha20 RFC 向量 + v2/AEAD 往返 + v1 旧包 + 篡改/错口令。

    没有 cryptography 时 v2 项自动跳过（只验 v1 与降级路径），仍然返回 0。
    完整的三模式测试见 `tests/locked_aead_test.py`。
    """
    key = bytes(range(32))
    nonce = bytes.fromhex("000000090000004a00000000")
    ks = _block(key, 1, nonce)
    want = ("10f1e7e4d13b5915500fdd1fa32071c4c7d1f4c733c068030422aa9ac3d46c4e"
            "d2826446079faa0914c2d705d98b02a2b5129cd1de164eb9cbd083e8a2503c4e")
    results = [("RFC 8439 向量（ChaCha20 那份还在用）", ks.hex() == want)]

    backend = crypto_backend()
    print("  后端：%s" % (("cryptography / %s（v2 AEAD）" % backend["aead"])
                          if backend["aead_available"]
                          else "标准库（v1；%s）" % backend["explain"]))
    blob = encrypt_bytes("hello 明文".encode("utf-8"), "pw", name="selftest.xllypkg")
    results.append((("往返（v2/AEAD）" if backend["aead_available"] else "往返（v1 降级）"),
                    decrypt_bytes(blob, "pw") == "hello 明文".encode("utf-8")))
    if backend["aead_available"]:
        results.append(("v2 包头 = XLLYPKG2|ver2|算法|nonce",
                        blob[:len(MAGIC2)] == MAGIC2 and blob[len(MAGIC2)] == VERSION
                        and blob[len(MAGIC2) + 1] == backend["cipher_id"]
                        and len(blob) > len(MAGIC2) + NONCE_LEN))
        # AAD 绑定：改包名里的一个字节 -> 认证失败
        bad_name = bytearray(blob)
        name_off = len(MAGIC2) + 2 + SALT_LEN + NONCE_LEN + 2
        bad_name[name_off] ^= 1
        try:
            decrypt_bytes(bytes(bad_name), "pw")
            results.append(("改包头/包名 -> 拒绝（AAD 认证）", False))
        except ValueError:
            results.append(("改包头/包名 -> 拒绝（AAD 认证）", True))
    else:
        results.append(("v2 降级为 v1（无 cryptography）",
                        blob[:len(MAGIC)] == MAGIC and blob[len(MAGIC)] == VER_SHAKE))
    # 老格式两条都必须还能解：不然服务器/历史上已有的包就成了砖
    for ver, label in ((VER_CHACHA, "v1/ChaCha20"), (VER_SHAKE, "v1/SHAKE256")):
        old = _encrypt_v1(b"legacy ok", "pw", ver)
        results.append(("老包（%s）仍能解" % label,
                        old[:len(MAGIC)] == MAGIC and old[len(MAGIC)] == ver
                        and decrypt_bytes(old, "pw") == b"legacy ok"))
    # 长度扫描：0 / 1 / 63 / 64 / 65 / 127 … 每块边界都过一遍
    ok_len = True
    for n in (0, 1, 2, 31, 63, 64, 65, 127, 128, 129, 4096 + 7, 65536 + 3):
        msg = bytes((i * 7 + 3) % 256 for i in range(n))
        if decrypt_bytes(encrypt_bytes(msg, "pw2"), "pw2") != msg:
            ok_len = False
            break
    results.append(("长度扫描 0/1/63/64/65/…", ok_len))
    bad = bytearray(blob)
    bad[-1] ^= 1
    try:
        decrypt_bytes(bytes(bad), "pw")
        results.append(("改一字节必失败", False))
    except ValueError:
        results.append(("改一字节必失败", True))
    try:
        decrypt_bytes(blob, "wrong")
        results.append(("口令错必失败", False))
    except ValueError:
        results.append(("口令错必失败", True))
    for name, ok in results:
        print("  [%s] %s" % ("ok" if ok else "!!", name))
    return 0 if all(ok for _n, ok in results) else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="xlly 加密封包/解锁（v2 AEAD；缺库降级 v1）")
    sub = ap.add_subparsers(dest="op", required=True)

    p = sub.add_parser("pack", help="把目录加密成一个 .xllypkg")
    p.add_argument("--src", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--pass", dest="password", default="")
    p.add_argument("--pass-file", default="")
    p.add_argument("--exclude", action="append", default=[])
    p.add_argument("--name-root", default=".")
    p.add_argument("--cipher", default="shake",
                   help="shake/aead=默认 v2 AEAD（AES-256-GCM 优先，缺 cryptography 时降级 v1）；"
                        " chacha20=强制旧 v1 格式（纯标准库，慢）")
    p.set_defaults(fn=cmd_pack)

    p = sub.add_parser("info", help="只看包头")
    p.add_argument("pkg")
    p.set_defaults(fn=cmd_info)

    p = sub.add_parser("unlock", help="解到一个目录（默认 /dev/shm）")
    p.add_argument("pkg")
    p.add_argument("--dest", default="")
    p.add_argument("--pass", dest="password", default="")
    p.add_argument("--pass-file", default="")
    p.add_argument("--keep", action="store_true", help="目标目录已存在时不清空")
    p.set_defaults(fn=cmd_unlock)

    p = sub.add_parser("run", help="解到内存 -> 执行命令 -> 擦掉明文")
    p.add_argument("pkg")
    p.add_argument("--dest", default="")
    p.add_argument("--pass", dest="password", default="")
    p.add_argument("--pass-file", default="")
    p.add_argument("--no-wipe", dest="wipe", action="store_false")
    p.add_argument("cmd", nargs=argparse.REMAINDER)
    p.set_defaults(fn=cmd_run, wipe=True)

    sub.add_parser("backend", help="查看加密后端（AEAD 可用性 / 降级原因）").set_defaults(
        fn=cmd_backend)

    sub.add_parser("selftest", help="密码学自检（RFC 向量/往返/篡改）").set_defaults(
        fn=lambda a: selftest())

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
