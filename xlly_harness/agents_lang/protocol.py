# -*- coding: utf-8 -*-
r"""agent's lang 的**协议层**：说清楚"一条消息长什么样、怎么证明是自己人"。

设计口径（刻意保守，跟本项目的其它模块一致）：
  · **纯标准库**：JSON 信封 + HMAC-SHA256 签名，不引第三方；
  · **一封信封**：所有方向的消息都是同一个结构，`kind` 决定怎么处理
    （hello/ping/status 是问答，notify 是通知，task 是**委托干活**，reply 是回信）；
  · **先验证后动手**：签名不对、字段不全、体积过大、目标不是本机 —— 一律拒绝，
    且拒绝时**说清楚为什么**（不静默丢包）；
  · **不转发**：本模块只负责"我 <-> 你"，不做中继（中继=给网络扫描/放大攻击留口子）。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid

PROTO = "xlly.agents.lang/1"

#: 允许的消息类型
# [2026-10-17 v2 M1] 新增 progress（worker->master 长任务进度）与 cancel（master->worker
# 合作式取消）。additive：旧端遇到新 kind 会明确回「这个类型我不处理」（service 默认分支），
# 不伪装成功；proto 字符串保持 xlly.agents.lang/1 不变。
# [2026-10-17 v2 M5] 新增 handoff（会话接力包，设计稿 §5.5.1）：包体在 extra.handoff，
# text 只放摘要；旧端同样走默认分支明确拒绝，不静默吞。
KINDS = ("hello", "ping", "status", "notify", "task", "reply", "progress", "cancel",
         "handoff")

#: 单条消息正文上限（字符）。超过直接拒，别把对端内存喂爆。
MAX_TEXT = 64 * 1024
#: 信封总大小上限（字节）
MAX_ENVELOPE = 256 * 1024


class BadEnvelope(ValueError):
    """信封不合法（字段缺失/类型不对/超限）。"""


def _now() -> float:
    return round(time.time(), 3)


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def make(kind: str, text: str = "", sender: str = "", to: str = "",
         reply_to: str = "", task_id: str = "", extra: dict = None,
         passphrase: str = None) -> dict:
    """造一个信封。`sender` 是本机在群里的名字（settings 里的 self_name）。

    `passphrase` 非 None 且带 extra 时，顺手把 `extra_sig` 算进信封
    （见 R3.3）：让对端能验 extra 完整性。缺省 None -> 不附 extra_sig
    （与旧端行为一致）。
    """
    k = str(kind or "").strip().lower()
    if k not in KINDS:
        raise BadEnvelope("未知消息类型：%r（可用：%s）" % (kind, "/".join(KINDS)))
    t = str(text or "")
    if len(t) > MAX_TEXT:
        raise BadEnvelope("正文过长：%d 字符（上限 %d）" % (len(t), MAX_TEXT))
    env = {"proto": PROTO, "id": new_id(), "kind": k, "from": str(sender or ""),
           "to": str(to or ""), "text": t, "ts": _now()}
    if reply_to:
        env["reply_to"] = str(reply_to)
    if task_id:
        env["task_id"] = str(task_id)
    if extra:
        env["extra"] = dict(extra)
    if passphrase is not None and env.get("extra") is not None:
        env["extra_sig"] = extra_sign(env["extra"], passphrase)
    return env


def dump(env: dict) -> bytes:
    """信封 -> 线格式（紧凑 JSON，UTF-8）。"""
    return json.dumps(env, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def load(raw) -> dict:
    """线格式 -> 信封。任何不合法的输入都抛 BadEnvelope（不返回半个信封）。"""
    if isinstance(raw, (bytes, bytearray)):
        if len(raw) > MAX_ENVELOPE:
            raise BadEnvelope("信封过大：%d 字节（上限 %d）" % (len(raw), MAX_ENVELOPE))
        try:
            raw = bytes(raw).decode("utf-8")
        except UnicodeDecodeError as e:
            raise BadEnvelope("不是 UTF-8：%s" % e)
    if isinstance(raw, str):
        try:
            env = json.loads(raw)
        except ValueError as e:
            raise BadEnvelope("不是合法 JSON：%s" % e)
    else:
        env = raw
    if not isinstance(env, dict):
        raise BadEnvelope("信封必须是 JSON 对象")
    if str(env.get("proto") or "") != PROTO:
        raise BadEnvelope("协议不匹配：%r（期望 %s）" % (env.get("proto"), PROTO))
    kind = str(env.get("kind") or "").strip().lower()
    if kind not in KINDS:
        raise BadEnvelope("未知消息类型：%r" % env.get("kind"))
    if not str(env.get("id") or ""):
        raise BadEnvelope("缺少 id")
    text = env.get("text")
    if text is not None and not isinstance(text, str):
        raise BadEnvelope("text 必须是字符串")
    if len(str(text or "")) > MAX_TEXT:
        raise BadEnvelope("正文过长（%d 字符）" % len(str(text or "")))
    out = dict(env)
    out["kind"] = kind
    out.setdefault("from", "")
    out.setdefault("to", "")
    out.setdefault("text", "")
    return out


# ── 群口令：证明"是自己人"────────────────────────────────────
def secret() -> str:
    """群口令来源（优先级）：环境变量 > config.AGENTS_LANG_TOKEN。

    为什么允许环境变量优先：容器/服务器上不该把口令写进 config.toml。
    """
    v = (os.environ.get("XLLY_AGENTS_TOKEN") or "").strip()
    if v:
        return v
    try:
        from .. import config as _c
        return str(getattr(_c, "AGENTS_LANG_TOKEN", "") or "").strip()
    except Exception:                                            # noqa: BLE001
        return ""


def sign(env: dict, passphrase: str = "") -> str:
    """给信封算签名（对 `id|kind|from|to|ts|text` 的规范串做 HMAC-SHA256）。"""
    key = (passphrase or secret() or "").encode("utf-8")
    if not key:
        return ""
    return hmac.new(key, canonical(env).encode("utf-8"), hashlib.sha256).hexdigest()


def canonical(env: dict) -> str:
    """只签**语义字段**：时间戳/正文/收发方。放 extra 进去会让对端改不动顺序。"""
    e = env or {}
    parts = [str(e.get("proto") or ""), str(e.get("id") or ""),
             str(e.get("kind") or ""), str(e.get("from") or ""),
             str(e.get("to") or ""), str(e.get("ts") or ""),
             str(e.get("text") or "")]
    return "\x1f".join(parts)


# ── [R3.3] extra 完整性签名（可选，兼容旧端）─────────────────
def canonical_extra(extra) -> str:
    """extra 的规范串：排序后的紧凑 JSON，保证字段顺序无关也能验签。

    与主签名分离：主签名只认 canonical() 那 7 个语义字段（不放 extra，
    否则对端改不动顺序）；extra 单独签，用于证明"附件没被篡改"。
    """
    return json.dumps(extra or {}, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def extra_sign(extra: dict, passphrase: str = "") -> str:
    """对 extra 规范串做与主签名同一把 HMAC-SHA256 钥匙的签名。"""
    key = (passphrase or secret() or "").encode("utf-8")
    if not key:
        return ""
    return hmac.new(key, canonical_extra(extra).encode("utf-8"),
                    hashlib.sha256).hexdigest()


def extra_verify(env: dict, got_sig=None, passphrase: str = "") -> tuple:
    """校验 extra_sig（若信封带）。返回 (ok, 原因)。

    兼容口径：信封没带 extra_sig -> 视为通过（旧端/未启用）；
    带了就必须对：错口令或被篡改 -> fail-closed 拒收。
    """
    gs = got_sig if got_sig is not None else (env or {}).get("extra_sig")
    if not gs:
        return True, ""
    want = extra_sign((env or {}).get("extra"), passphrase)
    if not want:
        return False, "本机没配群口令，拒收带 extra_sig 的消息"
    if not hmac.compare_digest(str(gs), want):
        return False, "extra_sig 不对（extra 被改过，或群口令不一致）"
    return True, ""


def control_env(body: dict) -> dict:
    """把"控制类"请求（队列 fetch/result）也折算成同一个信封形状来签名。

    为什么要折算：签名只认 canonical() 那 7 个字段。控制请求不是信封，
    但对端两边必须**算同一串**才能验签 —— 所以统一走这个函数，谁也别自己拼。
    """
    b = body or {}
    return {"proto": PROTO, "id": str(b.get("id") or "queue"),
            "kind": "ping", "from": str(b.get("from") or ""),
            "to": str(b.get("to") or ""),
            "ts": b.get("ts") or 0, "text": str(b.get("text") or "")}


#: `GET /v1/agents/lang/peers` 的固定挑战串。
# [2026-10-11 修·真 bug] 原来那个口用的是**服务端自己的名字**（from/to 都填服务端 self_name）
# 去验签 —— 客户端根本不可能算出同一串，于是这个口**谁调都是 401**（实测：带正确群口令也 401）。
# 改成双方都能算的常量挑战：客户端 P.sign_peers()，服务端 P.verify_peers()。
PEERS_ENV = {"proto": PROTO, "id": "peers", "kind": "ping",
             "from": "", "to": "", "ts": 0, "text": ""}


def sign_peers(passphrase: str = "") -> str:
    return sign(PEERS_ENV, passphrase)


def verify_peers(got_sig: str, passphrase: str = "") -> tuple:
    return verify(PEERS_ENV, got_sig, passphrase)


def sign_control(body: dict, passphrase: str = "") -> str:
    return sign(control_env(body), passphrase)


def verify_control(body: dict, got_sig: str, passphrase: str = "") -> tuple:
    return verify(control_env(body), got_sig, passphrase)


def verify(env: dict, got_sig: str, passphrase: str = "") -> tuple:
    """校验签名。返回 (ok, 原因)。**没配口令时一律拒绝**（fail-closed）。

    [R3.3] 信封自带 extra_sig 时一并校验：extra 被篡改 -> 拒收；
    不带 extra_sig（旧端/未启用）-> 兼容放行。
    """
    want = sign(env, passphrase)
    if not want:
        return False, ("本机没配群口令（config 的 [agents] token 或环境变量 "
                       "XLLY_AGENTS_TOKEN），拒收外来消息")
    if not got_sig:
        return False, "缺少签名（X-XLLY-Sig 头）"
    if not hmac.compare_digest(str(got_sig), want):
        return False, "签名不对（群口令不一致，或消息被改过）"
    ok, reason = extra_verify(env, env.get("extra_sig"), passphrase)
    if not ok:
        return False, reason
    return True, ""
