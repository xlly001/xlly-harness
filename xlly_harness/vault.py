
import os
import json
import base64
import hashlib
import hmac
from . import config

#: [0.44.2 修] 原来这里是 `VAULT_FILE = os.path.join(config.ROOT_DIR, ...)`
#: 导入期常量 —— 与 `persona/store._PREF` 同一个病：`config.ROOT_DIR` 会随
#: `XLLY_DATA` / 便携迁移 / 测试隔离变化，固化后写到**旧数据根**，看起来
#: "保存成功"却在另一台机器/另一次启动里找不到。改为惰性计算。
def vault_file():
    return os.path.join(config.ROOT_DIR, "vault.enc")


def vault_meta():
    return os.path.join(config.ROOT_DIR, "vault.meta")


def __getattr__(name):
    """兼容旧属性访问：`vault.VAULT_FILE` 仍可用，但每次取当前数据根。"""
    if name == "VAULT_FILE":
        return vault_file()
    if name == "VAULT_META":
        return vault_meta()
    raise AttributeError(name)


PBKDF2_ROUNDS = 200000

#: v2 格式标记。v1 是裸 base64（salt|nonce|ct|mac），没有版本位 —— 所以
#: 用「密文前缀」区分：v1 解出来是随机二进制，撞上 4 字节 magic 的概率可忽略，
#: 且即使撞上，AES-GCM 校验也会失败并给出「密码错误或密文损坏」，不会误读。
VAULT_MAGIC = b"XL2\x00"
VAULT_AAD = b"xlly-vault/2"
#: salt 16B + nonce 12B（GCM 标准长度）+ 至少 16B tag
_V2_HEAD = 16 + 12 + 16


def _aesgcm():
    """取标准 AEAD 实现。返回 (AESGCM 类, 不可用原因)。

    纪律：第三方 import 只在函数体内，且经 `optional_deps` 判断（见该模块头）。
    缺库不是错误 —— 走 v1 自研流密码并把原因如实带出去。
    """
    try:
        from . import optional_deps as od
        if not od.available("cryptography"):
            return None, od.explain("cryptography")
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        return AESGCM, ""
    except ImportError as e:
        # 库在但 import 失败（缺 DLL / 平台轮子不匹配）也要如实降级，不能崩。
        return None, "cryptography import 失败：%s" % e


def _keystream(key, nonce, length):
    out = b""
    counter = 0
    while len(out) < length:
        out += hashlib.sha256(key + nonce + counter.to_bytes(8, "big")).digest()
        counter += 1
    return out[:length]


def _derive(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                               salt, PBKDF2_ROUNDS, dklen=32)


def _encrypt_v1(data, password):
    """v1：SHA256 计数器流密码 + HMAC（自研，保留只为兼容旧保险库）。"""
    plaintext = json.dumps(data, ensure_ascii=False).encode("utf-8")
    salt = os.urandom(16)
    nonce = os.urandom(16)
    key = _derive(password, salt)
    stream = _keystream(key, nonce, len(plaintext))
    ct = bytes(a ^ b for a, b in zip(plaintext, stream))
    mac = hmac.new(key, salt + nonce + ct, hashlib.sha256).digest()
    return base64.b64encode(salt + nonce + ct + mac).decode("ascii")


def _decrypt_v1(blob, password):
    raw = base64.b64decode(blob)
    if len(raw) < 16 + 16 + 32:
        raise ValueError("密文过短")
    salt = raw[:16]
    nonce = raw[16:32]
    mac = raw[-32:]
    ct = raw[32:-32]
    key = _derive(password, salt)
    expected = hmac.new(key, salt + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(mac, expected):
        raise ValueError("密码错误或密文损坏")
    stream = _keystream(key, nonce, len(ct))
    pt = bytes(a ^ b for a, b in zip(ct, stream))
    return json.loads(pt.decode("utf-8"))


def encrypt_dict(data, password):
    """加密字典。优先 **AES-256-GCM**（标准 AEAD）；缺 `cryptography` 时降级 v1。

    返回的字符串自带格式位（v2 有 `XL2\\0` 前缀，v1 没有），`decrypt_dict`
    因此可以同时读两种格式 —— 升级不再是"要么全迁要么读不了"。
    """
    aes, _why = _aesgcm()
    if aes is None:
        return _encrypt_v1(data, password)
    plaintext = json.dumps(data, ensure_ascii=False).encode("utf-8")
    salt = os.urandom(16)
    key = _derive(password, salt)
    nonce = os.urandom(12)
    ct = aes(key).encrypt(nonce, plaintext, VAULT_AAD)
    return base64.b64encode(VAULT_MAGIC + salt + nonce + ct).decode("ascii")


def detect_format(blob):
    """`"v2"` / `"v1"` / `"?"` —— 给 doctor / CLI 报告用。"""
    try:
        raw = base64.b64decode(str(blob or ""), validate=False)
    except (ValueError, TypeError):        # binascii.Error 是 ValueError 子类
        return "?"
    if raw.startswith(VAULT_MAGIC):
        return "v2"
    return "v1" if len(raw) >= 16 + 16 + 32 else "?"


def decrypt_dict(blob, password):
    raw = base64.b64decode(blob)
    if raw.startswith(VAULT_MAGIC):
        body = raw[len(VAULT_MAGIC):]
        if len(body) < _V2_HEAD:
            raise ValueError("密文过短（v2）")
        salt, nonce, ct = body[:16], body[16:28], body[28:]
        aes, why = _aesgcm()
        if aes is None:
            # 不静默失败、也不假装"密码错"：缺库是环境问题，要给出可照做的说明。
            raise ValueError(
                "该保险库是 AEAD v2 格式，但本机缺少 cryptography（%s）。"
                "装好该库后重试；或先用有库的机器导出 v1 格式备份。" % why)
        key = _derive(password, salt)
        try:
            pt = aes(key).decrypt(nonce, ct, VAULT_AAD)
        except Exception as e:                               # noqa: BLE001
            # GCM 校验失败只有两种原因：密码错 / 密文被改。两种都值得留痕
            # （连续失败可能是有人在猜密码），但对用户统一说同一句。
            from .quiet import note as _qnote
            _qnote(e, "vault:aead-open")
            raise ValueError("密码错误或密文损坏") from e
        return json.loads(pt.decode("utf-8"))
    return _decrypt_v1(blob, password)


def exists():
    return os.path.exists(vault_file())


def save(secrets, password):
    """保存密钥库：**原子写**（tmp + fsync + replace）+ 0600。

    [2026-10-15 修·实跑发现] 原来是 `open(VAULT_FILE, "w")` **就地截断写**。
    写一半掉电 / U 盘被拔 = 保险库变成半截文件，而里面是**不可重建的密钥**
    （全项目其它存储都有 tmp+replace 与 `.corrupt` 留档，最敏感的这一个反而没有）。
    现在收口到 `utils.io.save_text`，失败如实返回 False 且**原文件不动**。
    刻意不做裸 `open` 兜底 —— 那正是这次要消灭的写法。
    """
    try:
        blob = encrypt_dict(secrets, password)
    except Exception as e:
        print(f"保存保险库失败（加密阶段）：{e}")
        return False
    try:
        from .utils.io import save_text
    except Exception as e:
        print(f"保存保险库失败：原子写模块不可用（{e}）")
        return False
    ok, why = save_text(vault_file(), blob)
    if not ok:
        print(f"保存保险库失败：{why}（原文件未被改动）")
        return False
    try:
        os.chmod(vault_file(), 0o600)
    except Exception as _e:
        from .quiet import note as _qnote
        _qnote(_e, "vault:66")
    return True


def load(password):
    if not exists():
        raise FileNotFoundError("保险库不存在")
    with open(vault_file(), "r", encoding="utf-8") as f:
        blob = f.read()
    return decrypt_dict(blob, password)


def prompt_password(confirm=False):
    import getpass
    for _ in range(3):
        try:
            p1 = getpass.getpass("密码：")
        except Exception:
            p1 = input("密码：")
        if not confirm:
            return p1
        try:
            p2 = getpass.getpass("再输一次：")
        except Exception:
            p2 = input("再输一次：")
        if p1 == p2:
            return p1
        print("两次不一致，重试")
    return ""


def apply_to_config(cfg, secrets):
    o = cfg.setdefault("openai", {})
    if secrets.get("openai_api_key"):
        o["api_key"] = secrets["openai_api_key"]
    if secrets.get("openai_base_url"):
        o["base_url"] = secrets["openai_base_url"]
    if secrets.get("ollama_base_url"):
        cfg.setdefault("ollama", {})["base_url"] = secrets["ollama_base_url"]
    return cfg
