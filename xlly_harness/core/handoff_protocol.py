# -*- coding: utf-8 -*-
"""跨设备任务交接协议：能力协商 → 上下文封包 → 幂等重放。

为什么单独一层
--------------
``core/handoff_context`` 解决「交接什么内容」，``core/handoff_transport`` 解决
「包怎么过去」，``core/handoff_security`` 解决「是不是对的人发的」。三者之间
缺一条**协议握手**：对端到底支不支持这版封包、同一份任务重复投递时会不会被
执行两次。本模块把这两件事写成可独立测试的纯函数，不依赖网络。

三段式
------
1. **能力协商** ``negotiate(remote_caps)``：先问对端「能不能接」。
   顺序固定：协议名 → 协议版本 → 封包 schema → 封包版本窗口 → 必需特性。
   任一项不满足即 ``ok=False``，给出稳定 ``code`` 与用户可读 ``notice``。
   协商通过才允许打包，避免「先打包再发现对端不认」。
2. **上下文封包** ``pack`` / ``unpack``：封包自带 ``version`` 与 ``checksum``。
   摘要覆盖 ``payload`` 的规范化 JSON（键排序 + 紧凑分隔），接收端重算后用
   ``hmac.compare_digest`` 比对。
3. **幂等重放** ``IdempotencyLedger`` + ``receive``：同一 ``handoff_id``
   只生效一次。首次 ``applied=True``；重复投递返回 ``duplicate=True`` 且
   **不调用**续跑回调；同一 id 不同校验和判 ``idempotency_conflict`` 拒收。

三条硬规矩
----------
1. **封包必须可 ``json.dumps``**：只允许 dict / list / str / int / float /
   bool / None。函数、lambda、set、bytes、自定义对象、元组、非字符串键、
   NaN/Infinity 一律在打包时报 :class:`UnserializableFieldError`，错误里带
   **字段路径**（如 ``payload.session.hook``）。**绝不**使用 ``default=str``
   把对象悄悄转成字符串——那会让对端拿到看似合法的假数据。
2. **版本不匹配只有一种行为：拒绝**。``VERSION_MISMATCH_POLICY = "reject"``，
   不降级、不「尽力解析」、不两头都试。上下文语义错位的代价高于跑不动；
   降级只允许发生在「对端不可达」这类环境问题（由传输层负责），协议层不做。
3. **幂等以台账为准**：生效记录落在 ``<root>/handoff-protocol/idempotency.json``，
   原子写 + fsync（复用 ``utils.io.save_json``）；台账损坏时改名
   ``.corrupt-<毫秒时间戳>`` 保留原文后重建空台账，绝不静默覆盖。

四端（Windows / Linux / macOS / Termux）只走标准库；文件锁用
``O_CREAT|O_EXCL``，不依赖 ``fcntl`` / ``msvcrt`` 等平台专属模块。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time

from ..utils.io import load_json, save_json

#: 封包自身的 schema（与 ``checkpoint_bundle`` / ``handoff_context`` 是不同维度）。
SCHEMA = "xlly.handoff.envelope"
#: 协商时对端必须声明的协议名。
PROTOCOL = "xlly.handoff.protocol"
#: 封包版本；语义变更必须升版本并提供迁移。
VERSION = 1
#: 接收端愿意解析的最低封包版本。
MIN_VERSION = 1
#: 协商协议版本（与封包版本分开演进）。
PROTOCOL_VERSION = 1
#: 校验和算法。
DIGEST_ALGO = "sha256"

#: 版本不匹配时**唯一**允许的行为：拒绝。改这个常量等于改协议语义。
VERSION_MISMATCH_POLICY = "reject"

#: 协商必须对上的特性集合。
REQUIRED_FEATURES = ("json_envelope", "checksum_sha256", "idempotent_replay")
SUPPORTED_FEATURES = REQUIRED_FEATURES

#: 幂等台账目录与文件名（相对调用方给定的数据根）。
LEDGER_DIRNAME = "handoff-protocol"
LEDGER_FILENAME = "idempotency.json"

#: JSON 安全扫描的上限：防止恶意深嵌套/超大对象把打包拖死。
MAX_DEPTH = 64
MAX_NODES = 200000
#: 台账文件锁：等 1 秒仍拿不到就显式报错；30 秒未释放视为陈旧锁。
LOCK_TIMEOUT = 1.0
LOCK_STALE_SECONDS = 30.0

_INF = float("inf")


# ── i18n 取词：新增 key 见交付词条块，并入前用中文兜底 ──────────────────

def _has_i18n_key(key: str) -> bool:
    try:
        from .. import i18n as _i18n
        return key in getattr(_i18n, "_MESSAGES", {}) or False
    except Exception:                                        # noqa: BLE001
        return False


def _msg(key: str, fallback: str, **kw) -> str:
    """取 i18n 文案；key 尚未并入 i18n 时退回中文兜底。

    ``key`` 仍是唯一标识，译文由交付词条块提供，解冻后原样并入
    ``i18n.py`` / ``i18n_data/*`` 即可自动切换。
    """
    text = None
    if _has_i18n_key(key):
        try:
            from ..i18n import t as _t
            text = _t(key, **kw)
        except Exception:                                    # noqa: BLE001
            text = None
    if text is None or text == key:
        try:
            return str(fallback).format(**kw)
        except (KeyError, IndexError, ValueError):
            return str(fallback)
    return text


# ── 安全取值（项目硬约束：禁止裸 int()/str() 造成连接截断）─────────────

def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _as_list(value) -> list:
    return value if isinstance(value, list) else []


def _as_str(value, default: str = "") -> str:
    if value is None:
        return default
    return str(value)


def _as_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _fmt_ts(value) -> str:
    """时间戳转可读文本；异常值返回 ``-``，不因展示失败中断交接。"""
    ts = _as_float(value, 0.0)
    if ts <= 0:
        return "-"
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
    except (OverflowError, OSError, ValueError):
        return "-"


# ── 异常：code 稳定，notice 用户可读，field 指向具体字段 ────────────────

class HandoffProtocolError(ValueError):
    """交接协议统一异常。``degraded`` 恒为假：协议层从不降级。"""

    code = "invalid_envelope"
    degraded = False

    def __init__(self, detail: str = "", *, notice: str = "", code: str = "",
                 field: str = "", **extra):
        self.detail = _as_str(detail)
        self.code = code or self.code
        self.field = _as_str(field)
        self.extra = dict(extra)
        self.degraded = False
        self.policy = VERSION_MISMATCH_POLICY
        self.notice = notice or _msg(
            "handoff.protocol.envelope.invalid",
            "交接封包结构非法：{detail}", detail=self.detail)
        super().__init__(self.detail or self.code)


class UnserializableFieldError(HandoffProtocolError):
    """字段无法 JSON 序列化；``field`` 就是出问题的字段路径。"""

    code = "unserializable_field"

    def __init__(self, field: str, kind: str):
        self.field = _as_str(field)
        self.kind = _as_str(kind)
        super().__init__(
            "%s: %s" % (self.field, self.kind),
            code=self.code, field=self.field, kind=self.kind,
            notice=_msg("handoff.protocol.envelope.unserializable",
                        "交接封包字段 {field} 无法序列化为 JSON（类型：{type}）"
                        "——已拒绝打包；请改为 JSON 原生类型（dict/list/str/"
                        "int/float/bool/null）。",
                        field=self.field, type=self.kind))


class SchemaMismatch(HandoffProtocolError):
    code = "schema_mismatch"


class VersionMismatch(HandoffProtocolError):
    code = "version_mismatch"


class ChecksumMismatch(HandoffProtocolError):
    code = "checksum_mismatch"


class CapabilityRejected(HandoffProtocolError):
    code = "capability_rejected"


# ── JSON 安全扫描：报字段路径，不靠 default=str 掩盖 ───────────────────

def _scan(value, path, depth, out, budget) -> None:
    budget[0] -= 1
    if budget[0] < 0:
        out.append((path, "too_large"))
        return
    if len(out) >= 20:
        return
    if depth > MAX_DEPTH:
        out.append((path, "too_deep"))
        return
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            out.append((path, "str_with_surrogates"))
        return
    if isinstance(value, int):
        return
    if isinstance(value, float):
        if value != value or value in (_INF, -_INF):
            out.append((path, "non_finite_float"))
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                out.append(("%s.%r" % (path, key), "non_str_key"))
                continue
            _scan(item, path + "." + key, depth + 1, out, budget)
        return
    if isinstance(value, list):
        for idx, item in enumerate(value):
            _scan(item, "%s[%d]" % (path, idx), depth + 1, out, budget)
        return
    out.append((path, type(value).__name__))


def json_unsafe_fields(value, *, root: str = "payload") -> list:
    """返回 ``[(字段路径, 类型或原因), ...]``；为空表示可安全 ``json.dumps``。"""
    out: list = []
    _scan(value, _as_str(root) or "payload", 0, out, [MAX_NODES])
    return out


def assert_json_safe(value, *, root: str = "payload") -> None:
    """打包前硬校验；不可序列化即抛错并点名第一个字段。"""
    bad = json_unsafe_fields(value, root=root)
    if bad:
        raise UnserializableFieldError(bad[0][0], bad[0][1])


# ── 规范化与校验和 ──────────────────────────────────────────────────

def canonical(payload) -> bytes:
    """规范化 JSON：键排序 + 紧凑分隔 + 拒绝 NaN/Infinity。"""
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)
    return text.encode("utf-8")


def checksum_of(payload) -> str:
    """``payload`` 的 SHA256（十六进制小写）。"""
    return hashlib.sha256(canonical(payload)).hexdigest()


# ── 第一段：能力协商 ────────────────────────────────────────────────

def local_capabilities() -> dict:
    """本机能力声明；对端拿它与 :func:`negotiate` 对账。"""
    return {
        "protocol": PROTOCOL,
        "protocol_version": PROTOCOL_VERSION,
        "envelope_schema": SCHEMA,
        "envelope_version": VERSION,
        "min_envelope_version": MIN_VERSION,
        "features": list(SUPPORTED_FEATURES),
        "version_mismatch_policy": VERSION_MISMATCH_POLICY,
    }


def _reject(code: str, detail: str, **extra) -> dict:
    """协商失败统一形状：``degraded`` 恒假，不伪装成本机单跑。"""
    out = {"ok": False, "applied": False, "degraded": False,
           "policy": VERSION_MISMATCH_POLICY, "code": code, "detail": detail,
           "notice": _msg("handoff.protocol.negotiate.rejected",
                          "能力协商未通过（{code}）：{detail}——本次交接未开始，"
                          "已拒收，不会降级成本机单跑。",
                          code=code, detail=detail)}
    out.update(extra)
    return out


def negotiate(remote_caps, *, require_features=None) -> dict:
    """判断对端能不能接这版封包。

    判定顺序固定（不两头都试）：
      1. 协议名；2. 协议版本；3. 封包 schema；
      4. 封包版本窗口 ``[min_envelope_version, envelope_version]`` 是否覆盖本机；
      5. 必需特性是否齐全。
    成功返回 ``ok=True`` 与协商出的版本/特性；失败返回稳定 ``code``。
    """
    caps = _as_dict(remote_caps)
    if not caps:
        return _reject("capabilities_missing", "对端未提供能力声明")

    peer_proto = _as_str(caps.get("protocol"))
    if peer_proto != PROTOCOL:
        return _reject("protocol_mismatch",
                       "protocol=%r（期望 %r）" % (peer_proto, PROTOCOL))

    peer_proto_ver = _as_int(caps.get("protocol_version"), -1)
    if peer_proto_ver != PROTOCOL_VERSION:
        return _reject("protocol_version_mismatch",
                       "protocol_version=%r（期望 %r）"
                       % (peer_proto_ver, PROTOCOL_VERSION))

    peer_schema = _as_str(caps.get("envelope_schema"))
    if peer_schema != SCHEMA:
        return _reject("schema_mismatch",
                       "envelope_schema=%r（期望 %r）"
                       % (peer_schema, SCHEMA))

    peer_min = _as_int(caps.get("min_envelope_version"), -1)
    peer_max = _as_int(caps.get("envelope_version"), -1)
    if not (peer_min >= 0 and peer_max >= peer_min and peer_min <= VERSION <= peer_max):
        return _reject("version_mismatch",
                       "对端支持 [%r, %r]，本机封包版本 %r"
                       % (peer_min, peer_max, VERSION),
                       peer_min=peer_min, peer_max=peer_max, local=VERSION)

    features = {_as_str(x) for x in _as_list(caps.get("features")) if _as_str(x)}
    required = REQUIRED_FEATURES if require_features is None else tuple(
        _as_str(x) for x in _as_list(require_features) if _as_str(x))
    missing = [f for f in required if f not in features]
    if missing:
        return _reject("missing_features", "缺少必需特性：%s" % ", ".join(missing),
                       missing_features=missing)

    return {
        "ok": True, "applied": False, "degraded": False,
        "policy": VERSION_MISMATCH_POLICY, "code": "ok",
        "protocol_version": PROTOCOL_VERSION,
        "envelope_version": VERSION,
        "features": sorted(features),
        "notice": _msg("handoff.protocol.negotiate.ok",
                       "能力协商通过：对端支持封包 v{version}，功能 {features}。",
                       version=VERSION, features=", ".join(sorted(features))),
    }


# ── 第二段：上下文封包 ──────────────────────────────────────────────

def pack(payload, *, handoff_id: str, session_id: str = "", origin: str = "",
         target: str = "", metadata=None, now=None, version: int = VERSION) -> dict:
    """生成可 ``json.dumps`` 的交接封包（不做 ``default=str`` 兜底）。

    不可序列化字段会在打包阶段抛 :class:`UnserializableFieldError`，
    ``field`` 指向具体路径（如 ``payload.session.hook``）。
    """
    hid = _as_str(handoff_id).strip()
    if not hid:
        raise HandoffProtocolError("handoff_id 不能为空", field="handoff_id")
    assert_json_safe(payload, root="payload")
    meta = dict(_as_dict(metadata))
    if meta:
        assert_json_safe(meta, root="metadata")

    created = _as_float(now if now is not None else time.time(), time.time())
    if created != created or created in (_INF, -_INF):
        created = time.time()
    envelope = {
        "schema": SCHEMA,
        "protocol": PROTOCOL,
        "protocol_version": PROTOCOL_VERSION,
        "version": _as_int(version, VERSION),
        "handoff_id": hid,
        "session_id": _as_str(session_id),
        "origin": _as_str(origin),
        "target": _as_str(target),
        "created_at": round(created, 3),
        "checksum": {"algo": DIGEST_ALGO, "value": checksum_of(payload),
                     "covers": "payload"},
        "payload": payload,
        "metadata": meta,
    }
    # 最终闸门：整包必须可序列化；这里不放 default=，异常即缺陷。
    try:
        json.dumps(envelope, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise HandoffProtocolError(
            "整包 JSON 序列化失败：%s" % exc, code="unserializable_field",
            notice=_msg("handoff.protocol.envelope.unserializable",
                        "交接封包字段 {field} 无法序列化为 JSON（类型：{type}）"
                        "——已拒绝打包；请改为 JSON 原生类型（dict/list/str/"
                        "int/float/bool/null）。",
                        field="envelope", type=type(exc).__name__))
    return envelope


def verify(envelope) -> dict:
    """硬校验封包：schema → 版本 → 结构 → 校验和。

    版本不匹配按 :data:`VERSION_MISMATCH_POLICY` **直接拒绝**，不降级。
    """
    env = _as_dict(envelope)
    if not env:
        raise HandoffProtocolError("envelope 不是对象", code="invalid_envelope")

    got_schema = _as_str(env.get("schema"))
    if got_schema != SCHEMA:
        raise SchemaMismatch(
            "schema=%r（期望 %r）" % (got_schema, SCHEMA),
            field="schema", got=got_schema, expect=SCHEMA,
            notice=_msg("handoff.protocol.envelope.schema_mismatch",
                        "交接封包 schema 不匹配：{got}（期望 {expect}）。",
                        got=got_schema, expect=SCHEMA))

    ver = env.get("version")
    if isinstance(ver, bool) or not isinstance(ver, int):
        raise VersionMismatch(
            "version=%r 不是整数" % (ver,), field="version",
            notice=_msg("handoff.protocol.envelope.version_mismatch",
                        "交接封包版本 {got} 不在支持范围 [{min}, {max}]"
                        "——按固定策略拒绝（不做降级解析），请升级后重试。",
                        got=ver, min=MIN_VERSION, max=VERSION))
    if ver < MIN_VERSION or ver > VERSION:
        raise VersionMismatch(
            "version=%r 不在 [%r, %r]" % (ver, MIN_VERSION, VERSION),
            field="version", got=ver, min=MIN_VERSION, max=VERSION,
            notice=_msg("handoff.protocol.envelope.version_mismatch",
                        "交接封包版本 {got} 不在支持范围 [{min}, {max}]"
                        "——按固定策略拒绝（不做降级解析），请升级后重试。",
                        got=ver, min=MIN_VERSION, max=VERSION))

    hid = _as_str(env.get("handoff_id")).strip()
    if not hid:
        raise HandoffProtocolError("handoff_id 不能为空", field="handoff_id")

    if "payload" not in env:
        raise HandoffProtocolError("缺少 payload", field="payload")

    digest = _as_dict(env.get("checksum"))
    algo = _as_str(digest.get("algo"))
    declared = _as_str(digest.get("value")).strip().lower()
    if algo != DIGEST_ALGO or not declared:
        raise ChecksumMismatch(
            "checksum 缺失或算法不支持：%r" % algo, field="checksum",
            notice=_msg("handoff.protocol.envelope.checksum_mismatch",
                        "交接封包校验和不符：声明 {declared} ≠ 重算 {computed}"
                        "——内容可能被截断或篡改，已拒收。",
                        declared=declared[:16] or "-", computed="-"))
    computed = checksum_of(env.get("payload"))
    if not hmac.compare_digest(declared, computed):
        raise ChecksumMismatch(
            "declared=%s computed=%s" % (declared[:16], computed[:16]),
            field="checksum",
            notice=_msg("handoff.protocol.envelope.checksum_mismatch",
                        "交接封包校验和不符：声明 {declared} ≠ 重算 {computed}"
                        "——内容可能被截断或篡改，已拒收。",
                        declared=declared[:16], computed=computed[:16]))

    return {
        "handoff_id": hid,
        "session_id": _as_str(env.get("session_id")),
        "origin": _as_str(env.get("origin")),
        "target": _as_str(env.get("target")),
        "version": ver,
        "protocol_version": _as_int(env.get("protocol_version"), 0),
        "checksum": computed,
    }


def verify_result(envelope) -> dict:
    """非抛异常版本；``policy`` 明确标出「拒绝」而非「降级」。"""
    try:
        info = verify(envelope)
    except HandoffProtocolError as exc:
        out = {"ok": False, "applied": False, "degraded": False,
               "policy": VERSION_MISMATCH_POLICY, "code": exc.code,
               "detail": exc.detail, "field": exc.field,
               "notice": exc.notice}
        out.update(exc.extra)
        return out
    out = {"ok": True, "applied": False, "degraded": False,
           "policy": VERSION_MISMATCH_POLICY, "code": "ok"}
    out.update(info)
    return out


def unpack(envelope) -> dict:
    """校验后取出内容；失败抛 :class:`HandoffProtocolError` 子类。"""
    info = verify(envelope)
    out = dict(info)
    out["payload"] = _as_dict(envelope).get("payload")
    out["metadata"] = dict(_as_dict(_as_dict(envelope).get("metadata")))
    return out


def save_envelope(envelope, path: str) -> str:
    """校验后原子落盘；写失败显式抛，绝不假装成功。"""
    verify(envelope)
    ok, why = save_json(_as_str(path), envelope)
    if not ok:
        raise HandoffProtocolError(
            "封包写入失败：%s" % why, code="write_failed", field="path",
            notice=_msg("handoff.protocol.envelope.write_failed",
                        "交接封包写入失败：{detail}——本次未落盘，请检查磁盘/权限。",
                        detail=why))
    return _as_str(path)


def load_envelope(path: str) -> dict:
    """读取并硬校验；损坏/不完整/校验和不符都显式抛。"""
    data = load_json(_as_str(path), default=None)
    if not isinstance(data, dict):
        raise HandoffProtocolError(
            "封包不存在或不是对象：%s" % path, code="invalid_envelope",
            field="path")
    verify(data)
    return data


# ── 第三段：幂等台账 ────────────────────────────────────────────────

class _LedgerLock:
    """跨进程排它锁：``O_CREAT|O_EXCL``，不依赖平台专属模块。

    拿不到锁**不阻塞到底**：超时后显式报 ``ledger_busy``，避免整机挂起；
    30 秒未释放视为崩溃残留，清掉重抢。
    """

    def __init__(self, path: str, *, timeout: float = LOCK_TIMEOUT,
                 stale: float = LOCK_STALE_SECONDS):
        self.path = path
        self.timeout = max(0.0, _as_float(timeout, LOCK_TIMEOUT))
        self.stale = max(1.0, _as_float(stale, LOCK_STALE_SECONDS))
        self.acquired = False

    def _is_stale(self) -> bool:
        try:
            return (time.time() - os.path.getmtime(self.path)) > self.stale
        except OSError:
            return False

    def _break_stale(self) -> None:
        try:
            os.remove(self.path)
        except OSError:
            pass

    def __enter__(self):
        deadline = time.time() + self.timeout
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR)
                os.close(fd)
                self.acquired = True
                return self
            except FileExistsError:
                if self._is_stale():
                    self._break_stale()
                    continue
                if time.time() >= deadline:
                    raise HandoffProtocolError(
                        "幂等台账被占用：%s" % self.path, code="ledger_busy",
                        field="ledger",
                        notice=_msg("handoff.protocol.ledger.busy",
                                    "幂等台账正被其他进程占用（{path}）——"
                                    "为避免重复执行，本次交接暂缓，请稍后重试。",
                                    path=self.path))
                time.sleep(0.01)

    def __exit__(self, *exc_info):
        if self.acquired:
            try:
                os.remove(self.path)
            except OSError:
                pass
            self.acquired = False
        return False


def _empty_ledger() -> dict:
    return {
        "schema": SCHEMA + ".ledger",
        "version": 1,
        "seq": 0,
        "applied_total": 0,
        "duplicate_total": 0,
        "entries": {},
    }


def _normalize_entry(hid: str, row) -> dict:
    item = _as_dict(row)
    return {
        "handoff_id": hid,
        "status": _as_str(item.get("status") or "unknown"),
        "checksum": _as_str(item.get("checksum")),
        "attempts": max(0, _as_int(item.get("attempts"), 0)),
        "first_seen_at": _as_float(item.get("first_seen_at"), 0.0),
        "last_seen_at": _as_float(item.get("last_seen_at"), 0.0),
        "seq": max(0, _as_int(item.get("seq"), 0)),
        "result": item.get("result"),
        "error": _as_str(item.get("error")),
    }


def _normalize_ledger(data) -> dict:
    out = _empty_ledger()
    src = _as_dict(data)
    out["seq"] = max(0, _as_int(src.get("seq"), 0))
    out["applied_total"] = max(0, _as_int(src.get("applied_total"), 0))
    out["duplicate_total"] = max(0, _as_int(src.get("duplicate_total"), 0))
    for hid, row in _as_dict(src.get("entries")).items():
        if isinstance(hid, str) and hid:
            out["entries"][hid] = _normalize_entry(hid, row)
    return out


def _ledger_safe_result(result) -> dict:
    """台账里只存 JSON 原生值；非原生结果只记类型，不 ``default=str``。"""
    if result is None:
        return {"value": None, "type": "NoneType"}
    bad = json_unsafe_fields(result, root="result")
    if bad:
        return {"value": None, "type": type(result).__name__,
                "note": "non_json_result", "rejected_field": bad[0][0]}
    return {"value": result, "type": type(result).__name__}


class IdempotencyLedger:
    """按 ``handoff_id`` 记账的幂等台账（每次变更都原子写盘）。

    ``begin`` 只有 ``new`` / ``retry`` 两种状态允许真正续跑；``duplicate``
    表示已生效过，``conflict`` 表示同一 id 换了内容，``in_progress`` 表示
    另一个进程正在处理——这三类都**不得**再次执行副作用。
    """

    def __init__(self, root: str):
        self.root = os.path.abspath(_as_str(root) or ".")
        self.dir = os.path.join(self.root, LEDGER_DIRNAME)
        os.makedirs(self.dir, exist_ok=True)
        self.path = os.path.join(self.dir, LEDGER_FILENAME)
        self.lock_path = self.path + ".lock"
        self.last_notice = ""
        self._data = self._read_disk()

    # 读盘 / 落盘 ---------------------------------------------------

    def _read_disk(self) -> dict:
        """读台账；损坏则改名 ``.corrupt-<毫秒>`` 保留原文后重建空台账。"""
        if not os.path.exists(self.path):
            return _empty_ledger()
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, UnicodeDecodeError, ValueError):
            backup = "%s.corrupt-%d" % (self.path, int(time.time() * 1000))
            try:
                os.replace(self.path, backup)
            except OSError:
                backup = ""
            self.last_notice = _msg(
                "handoff.protocol.ledger.corrupt",
                "幂等台账损坏，已改名为 {backup} 并重建空台账"
                "（原文件保留，未删除）。", backup=backup or "-")
            return _empty_ledger()
        return _normalize_ledger(data)

    def _save(self, data: dict) -> None:
        ok, why = save_json(self.path, data)
        if not ok:
            raise HandoffProtocolError(
                "幂等台账写入失败：%s" % why, code="ledger_write_failed",
                field="ledger",
                notice=_msg("handoff.protocol.ledger.write_failed",
                            "幂等台账写入失败：{detail}——本次交接未记账，"
                            "为避免重复执行，请先修复存储。", detail=why))

    # 查询 ---------------------------------------------------------

    def lookup(self, handoff_id: str) -> dict:
        """只读查询（不落盘）；不存在返回空字典。"""
        hid = _as_str(handoff_id).strip()
        return dict(_as_dict(self._read_disk()["entries"].get(hid)))

    def stats(self) -> dict:
        data = self._read_disk()
        by_status: dict = {}
        for row in _as_dict(data.get("entries")).values():
            status = _as_str(_as_dict(row).get("status") or "unknown")
            by_status[status] = by_status.get(status, 0) + 1
        return {
            "path": self.path,
            "entries": len(_as_dict(data.get("entries"))),
            "applied_total": _as_int(data.get("applied_total"), 0),
            "duplicate_total": _as_int(data.get("duplicate_total"), 0),
            "by_status": by_status,
            "notice": self.last_notice,
        }

    # 状态迁移 -----------------------------------------------------

    def begin(self, handoff_id: str, checksum: str) -> dict:
        """登记一次投递；返回 ``state`` 决定调用方能不能执行副作用。"""
        hid = _as_str(handoff_id).strip()
        if not hid:
            raise HandoffProtocolError("handoff_id 不能为空", field="handoff_id")
        with _LedgerLock(self.lock_path):
            data = self._read_disk()
            entries = _as_dict(data.get("entries"))
            entry = _as_dict(entries.get(hid))
            now = round(time.time(), 3)
            if not entry:
                data["seq"] = _as_int(data.get("seq"), 0) + 1
                entry = {
                    "handoff_id": hid, "status": "running",
                    "checksum": _as_str(checksum), "attempts": 1,
                    "first_seen_at": now, "last_seen_at": now,
                    "seq": data["seq"], "result": None, "error": "",
                }
                entries[hid] = entry
                data["entries"] = entries
                self._save(data)
                self._data = data
                return {"state": "new", "entry": dict(entry),
                        "seq": entry["seq"]}

            old_sum = _as_str(entry.get("checksum"))
            if old_sum != _as_str(checksum):
                return {"state": "conflict", "entry": dict(entry),
                        "expected": old_sum, "got": _as_str(checksum)}

            entry["last_seen_at"] = now
            entry["attempts"] = _as_int(entry.get("attempts"), 0) + 1
            status = _as_str(entry.get("status"))
            entries[hid] = entry
            data["entries"] = entries
            if status == "done":
                data["duplicate_total"] = _as_int(
                    data.get("duplicate_total"), 0) + 1
                self._save(data)
                self._data = data
                return {"state": "duplicate", "entry": dict(entry),
                        "result": entry.get("result")}
            if status == "failed":
                entry["status"] = "running"
                entry["error"] = ""
                self._save(data)
                self._data = data
                return {"state": "retry", "entry": dict(entry)}
            self._save(data)
            self._data = data
            return {"state": "in_progress", "entry": dict(entry)}

    def complete(self, handoff_id: str, result=None) -> dict:
        """标记生效完成；只有真正执行过的投递才可以调到这一步。"""
        hid = _as_str(handoff_id).strip()
        with _LedgerLock(self.lock_path):
            data = self._read_disk()
            entry = _as_dict(_as_dict(data.get("entries")).get(hid))
            if not entry:
                raise HandoffProtocolError(
                    "台账中不存在 handoff_id=%s" % hid, code="ledger_missing",
                    field="ledger")
            entry["status"] = "done"
            entry["error"] = ""
            entry["result"] = _ledger_safe_result(result)
            entry["last_seen_at"] = round(time.time(), 3)
            data["entries"][hid] = entry
            data["applied_total"] = _as_int(data.get("applied_total"), 0) + 1
            self._save(data)
            self._data = data
            return dict(entry)

    def fail(self, handoff_id: str, error: str = "") -> dict:
        """续跑失败：标 ``failed``，允许下次同校验和重试（不算已生效）。"""
        hid = _as_str(handoff_id).strip()
        with _LedgerLock(self.lock_path):
            data = self._read_disk()
            entry = _as_dict(_as_dict(data.get("entries")).get(hid))
            if not entry:
                return {}
            entry["status"] = "failed"
            entry["error"] = _as_str(error)
            entry["last_seen_at"] = round(time.time(), 3)
            data["entries"][hid] = entry
            self._save(data)
            self._data = data
            return dict(entry)


# ── 三段合流：接收端一次调用完成全部判定 ─────────────────────────────

def receive(envelope, ledger, resume=None) -> dict:
    """接收端入口：校验封包 → 台账判定 → 首次才续跑 → 回报。

    ``resume(payload)`` 只在 ``state`` 为 ``new`` / ``retry`` 时调用；
    重复投递绝不调用（这正是「同一 handoff_id 只生效一次」的落点）。
    """
    info = verify(envelope)
    if ledger is None or not hasattr(ledger, "begin"):
        raise TypeError("ledger 必须是 IdempotencyLedger")
    if resume is not None and not callable(resume):
        raise TypeError("resume 必须是可调用对象")

    attempt = ledger.begin(info["handoff_id"], info["checksum"])
    state = _as_str(attempt.get("state"))
    hid = info["handoff_id"]

    if state == "duplicate":
        row = _as_dict(attempt.get("entry"))
        return {
            "ok": True, "applied": False, "duplicate": True,
            "code": "duplicate", "handoff_id": hid,
            "seq": _as_int(row.get("seq"), 0),
            "result": attempt.get("result"),
            "notice": _msg("handoff.protocol.replay.duplicate",
                           "交接 {handoff_id} 是重复投递：该封包已于 {first_seen}"
                           " 生效，本次不再执行（幂等拦截）。",
                           handoff_id=hid,
                           first_seen=_fmt_ts(row.get("first_seen_at"))),
        }
    if state == "conflict":
        return {
            "ok": False, "applied": False, "duplicate": False,
            "code": "idempotency_conflict", "handoff_id": hid,
            "expected": _as_str(attempt.get("expected")),
            "got": _as_str(attempt.get("got")),
            "notice": _msg("handoff.protocol.replay.conflict",
                           "交接 {handoff_id} 校验和与已生效记录不一致"
                           "（{old} ≠ {new}）——疑似改包重放，已拒收。",
                           handoff_id=hid,
                           old=_as_str(attempt.get("expected"))[:16] or "-",
                           new=_as_str(attempt.get("got"))[:16] or "-"),
        }
    if state == "in_progress":
        return {
            "ok": False, "applied": False, "duplicate": False,
            "code": "in_progress", "handoff_id": hid,
            "notice": _msg("handoff.protocol.replay.in_progress",
                           "交接 {handoff_id} 正在处理中（状态 running），"
                           "为避免重复执行本次不续跑；请稍后查询结果。",
                           handoff_id=hid),
        }

    payload = _as_dict(envelope).get("payload")
    try:
        result = resume(payload) if resume is not None else None
    except Exception as exc:
        ledger.fail(hid, "%s: %s" % (type(exc).__name__, exc))
        raise
    entry = ledger.complete(hid, result)
    return {
        "ok": True, "applied": True, "duplicate": False,
        "code": "applied", "handoff_id": hid,
        "seq": _as_int(entry.get("seq"), 0),
        "result": result,
        "notice": _msg("handoff.protocol.replay.applied",
                       "交接 {handoff_id} 首次生效：已续跑并记录（第 {seq} 次交接）。",
                       handoff_id=hid, seq=_as_int(entry.get("seq"), 0)),
    }


__all__ = [
    "SCHEMA", "PROTOCOL", "VERSION", "MIN_VERSION", "PROTOCOL_VERSION",
    "DIGEST_ALGO", "VERSION_MISMATCH_POLICY", "REQUIRED_FEATURES",
    "SUPPORTED_FEATURES", "HandoffProtocolError", "UnserializableFieldError",
    "SchemaMismatch", "VersionMismatch", "ChecksumMismatch",
    "CapabilityRejected", "json_unsafe_fields", "assert_json_safe",
    "canonical", "checksum_of", "local_capabilities", "negotiate", "pack",
    "verify", "verify_result", "unpack", "save_envelope", "load_envelope",
    "IdempotencyLedger", "receive",
]
