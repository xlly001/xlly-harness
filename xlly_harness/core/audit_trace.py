# -*- coding: utf-8 -*-
"""自主动作的审计轨迹：谁、何时、为何、依据哪条策略、用了哪张票据。

定位
----
Agent 自己决定做一件事时，事后必须能被追问五个问题：

1. **谁**做的——``actor``（设备标识 / 会话标识，由调用方给出）；
2. **什么时候**决定的——``decided_at``（调用方传入的时间戳，本模块不读时钟）；
3. **做了什么**——``action``；
4. **依据哪条策略**——``policy_decision``（四态之一）；
5. **用了哪张审批票据**——``ticket_id``。

本模块只做「记账 + 校验 + 重放 + 脱敏输出」，**不**判断策略、**不**签发票据、
**不**落盘、**不**联网。策略与票据的判定留在各自的模块里；这里负责让「做过
什么」在事后可核查，并且**不可被悄悄改写**。

七条契约（对应 ``tests/audit_trace_test.py`` 的断言）
----------------------------------------------------
1. **只追加（append-only）**：对外只有 ``append`` 一个写接口；没有 update /
   delete / remove / pop。历史条目以元组交还（``entries()``），条目本身是
   ``frozen`` dataclass，``detail`` 在写入时做深拷贝，写入后再改调用方手里的
   原字典也影响不到已入库的条目。写 5 条之后历史长度恒为 5，逐条字段与写入时
   的原始值完全一致（``dataclasses.asdict`` 深比较）。

2. **必填字段与「缺省」区分**：``ticket_id=None`` 表示「这次不需要审批」，
   ``ticket_id=""``（含全空白）表示「本该有票却是空的」，后者一律抛
   :class:`MissingTicket`。这两种情况**不会**被合并成同一个「没有票据」：
   「本该有票却没票」正是最需要被审计住的漏洞。本模块**不**根据
   ``policy_decision`` 反推「是不是该有票」——那需要认识 ``autonomy_policy``
   的内部语义，会把两条线耦死；是否传 ``""`` 由调用方显式声明。

3. **因果链**：``parent_id`` 指向父条目的 ``entry_id``，``None`` 表示链根，
   允许多个根。父 id 不存在抛 :class:`DanglingParentError`，成环抛
   :class:`ChainCycleError`；两者都带 ``position``，指明断在哪条条目上。
   自引用（``parent_id == entry_id``）在构造条目时就判为环。

4. **重放一致性**：``replay()`` 按 ``(decided_at, seq)`` 升序输出，同一时刻
   按 ``seq``。当调用方本来就是按时间顺序写入时，``dumps()`` 与
   ``render(replay())`` **逐字相同**（测试里做的是字符串相等断言，不是承诺）。

5. **不含敏感明文**：输出走可替换的 ``redact`` 钩子。默认规则：键名（不区分
   大小写）包含 ``key`` / ``token`` / ``secret`` / ``password`` 之一，且值是
   长度 ≥ 16 的字符串时，整值替换为 ``***``。测试有一条断言直接证明原文不
   出现在 ``dumps`` 结果里。

   **已知限制（如实保留，不偷偷放宽口径）**：``password: hunter2`` 的值只有
   7 个字符，不满足 16 的长度门槛，因此**不命中**。这条限制与
   ``core/secret_redactor.py`` 的既有安全口径一致（其赋值上下文正则同样以
   ``{16,}`` 为门槛）。**短口令是否应被脱敏属于 ``secret_redactor`` 的职责**：
   本模块不擅自降低门槛，是否放宽一律由那一侧统一裁定；测试里的
   ``assertIn("hunter2", trace.dumps())`` 只固定「当下事实」，不是「就这样定
   了」——将来那一侧改口径，本模块跟随并同步改断言，而不是反过来。

6. **不读时钟**：模块不导入 ``time``（测试用 ``inspect`` 断言），``decided_at``
   必填。没有调用方时间戳就不写条目，避免把不可复现伪装成事实。

7. **国际化**：模块不把自然语言写死在代码里；异常只带 ``message_key`` 与
   参数，文末 :data:`I18N_ENTRIES` 交 10 个预设语种（``zh / en / ja / ko /
   es / fr / de / ru / pt / zh-TW``）词条块，占位符跨语种一致。渲染辅助函数
   :func:`format_message` 的第一个形参故意叫 ``msg_key`` 而不是 ``key``，
   原因见该函数 docstring。

与其他模块的边界
----------------
* 不 import ``autonomy_policy``：四态以字符串常量镜像——``LOCAL_OK`` /
  ``NEED_REPORT`` / ``MUST_ASK`` / ``UNKNOWN``（见 :data:`POLICY_DECISIONS`），
  取值与 ``core/autonomy_policy.py`` 的 ``DECISIONS`` 逐字一致，避免并行
  开发期的跨线依赖；两侧取值若漂移，本模块的校验会直接拒绝未知状态，不会
  被静默放行。
* 不复用 ``core/secret_redactor.py`` 的正则：那套规则面向自由文本，本模块
  面向结构化 ``detail`` 的键值对，判据不同，复用会把两种口径缠在一起。
* 不落盘：轨迹的生命周期由持有它的调用方决定；要持久化请由调用方在
  ``append`` 成功后自行落盘。
* 摘要口径与 ``handoff_protocol`` / ``context_pack`` / ``step_ledger`` 对齐：
  canonical JSON（``ensure_ascii=False, sort_keys=True, separators=(",", ":"),
  allow_nan=False``）的 ``hashlib.sha256(...).hexdigest()``，见
  :func:`payload_digest` 与 :meth:`AuditTrace.digest`。跨模块对拍同一份内容
  时摘要逐字节相同（十六进制小写 64 字符），不会出现一边 hex、一边 base64。
  **``digest()`` 的输入面是「记录集合按 ``seq`` 排序后的规范形式」**，不是
  构造顺序：``from_entries`` 的入参顺序无语义（先按 ``seq`` 排序），只要
  记录内容与 ``seq`` 相同，摘要就相同。
* **无环形缓冲**：不做容量上限、不淘汰旧条目；``len()`` 只增不减。若将来
  需要封顶，必须按「丢弃本身也留一条已丢弃 N 条的记录」实现，否则审计可以
  悄悄消失——当前实现刻意没有这条路径。

零第三方依赖、纯标准库、无平台分支；本批仅 Windows 实跑。
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

__all__ = [
    "SCHEMA",
    "LANG_KEYS",
    "MESSAGE_KEYS",
    "I18N_ENTRIES",
    "POLICY_LOCAL_OK",
    "POLICY_NEED_REPORT",
    "POLICY_MUST_ASK",
    "POLICY_UNKNOWN",
    "POLICY_DECISIONS",
    "SECRET_MARKERS",
    "REDACTION_MASK",
    "MIN_SECRET_LENGTH",
    "AuditTraceError",
    "MissingTicket",
    "ChainError",
    "ChainCycleError",
    "DanglingParentError",
    "TraceConfigError",
    "AuditEntry",
    "AuditTrace",
    "check_chain",
    "default_redact",
    "format_message",
    "payload_digest",
]

#: 轨迹口径标识（进日志/快照自证，不参与语义判定）。
SCHEMA = "xlly.audit_trace/1"

#: 预设语种；与 ``xlly_harness/i18n.py`` 的 ``LANGS`` 同序（测试会校验）。
LANG_KEYS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

# ── 策略四态（字符串镜像，不 import autonomy_policy）──────────────
#: 本地直接执行，无需询问。
POLICY_LOCAL_OK = "LOCAL_OK"
#: 可以自主执行，但结束后必须上报。
POLICY_NEED_REPORT = "NEED_REPORT"
#: 执行前必须获得人工授权（对应审批票据）。
POLICY_MUST_ASK = "MUST_ASK"
#: 规则表里没有这个动作（未匹配不等于放行）。
POLICY_UNKNOWN = "UNKNOWN"

#: 四态全集；取值与 ``core/autonomy_policy.py`` 的 ``DECISIONS`` 逐字一致，
#: 这里只做字符串镜像、不 import 对方模块，避免并行开发期的跨线依赖。
POLICY_DECISIONS = (POLICY_LOCAL_OK, POLICY_NEED_REPORT,
                    POLICY_MUST_ASK, POLICY_UNKNOWN)

# ── 脱敏口径 ──────────────────────────────────────────────────
#: 键名命中这些子串（不区分大小写）即视为「像密钥」。
SECRET_MARKERS = ("key", "token", "secret", "password")
#: 掩码文本；不保留首尾字符（结构化字段无需靠前后缀辨认格式）。
REDACTION_MASK = "***"
#: 长度门槛：低于该长度的值不命中（见模块 docstring 的已知限制）。
MIN_SECRET_LENGTH = 16

#: 异常文案的 i18n key；代码里只出现 key，不写语种文本。
MESSAGE_KEYS = {
    "missing_ticket": "core.audit_trace.error.missing_ticket",
    "dangling_parent": "core.audit_trace.error.dangling_parent",
    "cycle": "core.audit_trace.error.cycle",
    "bad_field": "core.audit_trace.error.bad_field",
}


# ── 文案渲染入口（形参固定叫 msg_key）────────────────────────────
def format_message(msg_key: str, lang: str = "zh", **params: Any) -> str:
    """按 :data:`I18N_ENTRIES` 渲染一条用户可见文案。

    第一个形参故意叫 ``msg_key`` 而不是 ``key``：调用方经常把占位符直接展开
    成关键字参数，若其中一个占位符叫 ``key``，形参同名就会触发
    ``TypeError: got multiple values for argument 'key'``。本项目已两次踩到
    这个坑，故此处固定命名 ``msg_key``。

    找不到词条时返回 ``msg_key`` 本身（机器码，不是自然语言）；找不到对应
    语种时回退到 ``zh``；占位符对不上时抛 ``KeyError``（调用方编码错误，
    不静默留下 ``{xxx}``）。
    """
    if not isinstance(msg_key, str):
        return ""
    entry = I18N_ENTRIES.get(msg_key)
    if entry is None:
        return msg_key
    template = entry.get(lang) or entry.get("zh") or msg_key
    return template.format(**params)


# ── 异常 ──────────────────────────────────────────────────────
class AuditTraceError(ValueError):
    """审计轨迹错误基类；只带 ``message_key`` 与参数，不拼死文案。"""

    def __init__(self, msg_key: str, **params: Any) -> None:
        self.message_key = msg_key
        self.message_params = dict(params)
        super().__init__(format_message(msg_key, **params))


class MissingTicket(AuditTraceError):
    """``ticket_id=""``：本该有票据却是空的（与 ``None`` 严格区分）。"""

    def __init__(self, actor: str, action: str) -> None:
        self.actor = actor
        self.action = action
        super().__init__(MESSAGE_KEYS["missing_ticket"],
                         actor=actor, action=action)


class ChainError(AuditTraceError):
    """因果链错误基类；``position`` 指出断链/成环的条目 id。"""

    position = ""

    def __init__(self, msg_key: str, position: str, **params: Any) -> None:
        self.position = position
        super().__init__(msg_key, position=position, **params)


class ChainCycleError(ChainError):
    """``parent_id`` 链成环；``path`` 是走到重复点时的路径。"""

    def __init__(self, position: str, path: Iterable[str]) -> None:
        self.path = tuple(path)
        super().__init__(MESSAGE_KEYS["cycle"], position, path=self.path)


class DanglingParentError(ChainError):
    """``parent_id`` 指向不存在的条目；``position`` 是子条目 id。"""

    def __init__(self, position: str, parent_id: str) -> None:
        self.parent_id = parent_id
        super().__init__(MESSAGE_KEYS["dangling_parent"], position,
                         parent=parent_id)


class TraceConfigError(AuditTraceError):
    """字段/类型级配置错误（非空字符串、有限数值、JSON 风格 detail 等）。"""

    def __init__(self, field_name: str, value: Any, expectation: str) -> None:
        self.field = field_name
        self.value = value
        self.expectation = expectation
        super().__init__(MESSAGE_KEYS["bad_field"], field=field_name,
                         value=repr(value), expectation=expectation)


# ── 入参校验 ──────────────────────────────────────────────────
def _check_text(field_name: str, value: Any) -> str:
    """非空 ``str`` 校验；只判类型与是否全空白，不改写原值。"""
    if not isinstance(value, str) or not value.strip():
        raise TraceConfigError(field_name, value, "a non-empty string")
    return value


def _check_int(field_name: str, value: Any, minimum: int = 0) -> int:
    """``int`` 校验：拒绝 ``bool``（``True`` 是 ``int`` 子类）与下界违例。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise TraceConfigError(field_name, value, "an int >= %d" % minimum)
    return value


def _check_number(field_name: str, value: Any) -> Any:
    """有限数值校验：接受 ``int`` / ``float``，拒绝 ``bool`` / ``NaN`` / ``inf``。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TraceConfigError(field_name, value, "a finite number")
    if not math.isfinite(float(value)):
        raise TraceConfigError(field_name, value, "a finite number")
    return value


def _copy_detail(value: Any, path: str, seen: set) -> Any:
    """把 ``detail`` 深拷贝成 JSON 风格值；拒绝环引用与不可序列化类型。"""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise TraceConfigError(path, value, "a finite number")
        return float(value)
    if isinstance(value, Mapping):
        oid = id(value)
        if oid in seen:
            raise TraceConfigError(path, "<cycle>",
                                   "a JSON-like value without cycles")
        for name in value.keys():
            if not isinstance(name, str):
                raise TraceConfigError(path, name, "string mapping keys")
        seen.add(oid)
        try:
            return {name: _copy_detail(value[name], "%s.%s" % (path, name), seen)
                    for name in value.keys()}
        finally:
            seen.discard(oid)
    if isinstance(value, (list, tuple)):
        oid = id(value)
        if oid in seen:
            raise TraceConfigError(path, "<cycle>",
                                   "a JSON-like value without cycles")
        seen.add(oid)
        try:
            items = [_copy_detail(item, "%s[%d]" % (path, index), seen)
                     for index, item in enumerate(value)]
        finally:
            seen.discard(oid)
        return tuple(items) if isinstance(value, tuple) else items
    raise TraceConfigError(path, value, "a JSON-like value")


# ── 条目 ──────────────────────────────────────────────────────
@dataclass(frozen=True)
class AuditEntry:
    """一条审计记录（不可变；``detail`` 在构造时深拷贝）。

    ``entry_id`` 由 :class:`AuditTrace` 按 ``at-<6 位序号>`` 生成；``seq`` 是
    只增不减的写入序号，用于同一时刻的重放排序。两者都进 ``dumps``，便于
    外面拿着日志回查 ``parent_id``。
    """

    entry_id: str
    seq: int
    actor: str
    action: str
    decided_at: float
    policy_decision: str
    parent_id: Optional[str] = None
    ticket_id: Optional[str] = None
    detail: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _check_text("entry_id", self.entry_id)
        _check_int("seq", self.seq, 1)
        _check_text("actor", self.actor)
        _check_text("action", self.action)
        _check_number("decided_at", self.decided_at)
        if self.policy_decision not in POLICY_DECISIONS:
            raise TraceConfigError(
                "policy_decision", self.policy_decision,
                "one of %s" % (POLICY_DECISIONS,))
        _check_parent(self)
        _check_ticket(self)
        _check_detail(self)


def _check_parent(entry: AuditEntry) -> None:
    """``parent_id`` 允许 ``None``；自引用（自己是自己的父）直接判环。"""
    value = entry.parent_id
    if value is None:
        return
    if not isinstance(value, str) or not value.strip():
        raise TraceConfigError("parent_id", value,
                               "None or a non-empty entry id")
    if value == entry.entry_id:
        raise ChainCycleError(entry.entry_id, (entry.entry_id, value))


def _check_ticket(entry: AuditEntry) -> None:
    """``None`` = 不需要审批；``""`` / 全空白 = 本该有票却没票。"""
    value = entry.ticket_id
    if value is None:
        return
    if not isinstance(value, str):
        raise TraceConfigError("ticket_id", value,
                               "None or a non-empty string")
    if not value.strip():
        raise MissingTicket(entry.actor, entry.action)


def _check_detail(entry: AuditEntry) -> None:
    """``detail`` 必须是映射，并深拷贝成 JSON 风格值后替换。"""
    if isinstance(entry.detail, Mapping):
        copied = _copy_detail(entry.detail, "detail", set())
    else:
        raise TraceConfigError("detail", entry.detail, "a mapping")
    object.__setattr__(entry, "detail", copied)


# ── 因果链 ────────────────────────────────────────────────────
def _index_entries(entries: Iterable[AuditEntry]) -> Dict[str, Optional[str]]:
    """建立 ``entry_id -> parent_id`` 索引；顺带拒绝重复 id / 重复 seq。"""
    parent_of: Dict[str, Optional[str]] = {}
    seqs = set()
    for entry in entries:
        if not isinstance(entry, AuditEntry):
            raise TraceConfigError("entries", entry, "AuditEntry instances")
        if entry.entry_id in parent_of:
            raise TraceConfigError("entry_id", entry.entry_id,
                                   "a unique entry id")
        if entry.seq in seqs:
            raise TraceConfigError("seq", entry.seq,
                                   "a unique sequence number")
        seqs.add(entry.seq)
        parent_of[entry.entry_id] = entry.parent_id
    return parent_of


def check_chain(entries: Iterable[AuditEntry]) -> None:
    """校验一整组条目的因果链；通过返回 ``None``，否则抛链错误。

    * 悬空父：父 id 不在条目集合里 -> :class:`DanglingParentError`；
    * 成环：顺着 ``parent_id`` 走回已访问节点 -> :class:`ChainCycleError`；
    * 多个 ``parent_id is None`` 的根是合法的。
    """
    items = list(entries)
    parent_of = _index_entries(items)
    resolved = set()
    for entry in items:
        path: List[str] = []
        local = set()
        cursor: Optional[str] = entry.entry_id
        while cursor is not None:
            if cursor in local:
                raise ChainCycleError(cursor, tuple(path + [cursor]))
            if cursor in resolved:
                break
            local.add(cursor)
            path.append(cursor)
            parent = parent_of.get(cursor)
            if parent is not None and parent not in parent_of:
                raise DanglingParentError(cursor, parent)
            cursor = parent
        resolved.update(local)


# ── 脱敏 ──────────────────────────────────────────────────────
def _looks_secret(field_name: Any) -> bool:
    """键名是否含密钥标记（不区分大小写）；``monkey`` 也会命中，宁可多掩。"""
    if not isinstance(field_name, str):
        return False
    lowered = field_name.lower()
    return any(marker in lowered for marker in SECRET_MARKERS)


def default_redact(field_name: str, value: Any) -> Any:
    """默认脱敏规则：像密钥的键 + 长度 ≥ 16 的字符串 -> ``***``。

    已知限制：``password: hunter2`` 的值短于 16，不命中（见模块 docstring）；
    本函数**不**为这条限制放宽门槛，否则会改变既有安全口径。
    """
    if not isinstance(value, str):
        return value
    if len(value) < MIN_SECRET_LENGTH:
        return value
    if _looks_secret(field_name):
        return REDACTION_MASK
    return value


def _redact_tree(redactor: Callable[[str, Any], Any], value: Any,
                 field_name: str) -> Any:
    """递归应用脱敏钩子；只作用于输出副本，不改已入库的条目。"""
    if isinstance(value, Mapping):
        return {name: _redact_tree(redactor, value[name], name)
                for name in value.keys()}
    if isinstance(value, (list, tuple)):
        return [_redact_tree(redactor, item, field_name) for item in value]
    return redactor(field_name, value)


# ── 摘要 ──────────────────────────────────────────────────────
def _canonical_json(payload: Any) -> str:
    """唯一 canonical 写法：键排序、紧凑分隔、拒绝 NaN/Infinity。

    与 ``handoff_protocol.canonical`` 第 269-273 行、``event_journal._canonical``
    第 245-253 行的参数逐项一致；参数一变，跨模块摘要就对不上。
    """
    return json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def payload_digest(payload: Any) -> str:
    """任意 JSON 形状内容的 SHA-256（小写十六进制 64 字符）。

    口径与既有模块一致：``sha256(canonical(payload))``，**不是** base64，也
    不用内置 ``hash()``。同一份内容在本模块与
    ``handoff_protocol.checksum_of`` / ``context_pack.PackResult.digest``
    算出的字符串逐字节相同，便于跨模块对拍。
    """
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


# ── 轨迹库 ────────────────────────────────────────────────────
class AuditTrace:
    """内存审计轨迹：只追加、可重放、输出脱敏。

    线程安全**不做承诺**（本批不加锁）：调用方若跨线程共享，请自己串行化。
    模块无 I/O、无全局状态，实例之间互不影响。
    """

    def __init__(self, redactor: Optional[Callable[[str, Any], Any]] = None
                 ) -> None:
        if redactor is not None and not callable(redactor):
            raise TraceConfigError("redactor", redactor,
                                   "a callable or None")
        self._redact = default_redact if redactor is None else redactor
        self._entries: List[AuditEntry] = []
        self._by_id: Dict[str, AuditEntry] = {}
        self._seq = 0

    def __len__(self) -> int:
        """已入库条目总数（只增不减）。"""
        return len(self._entries)

    # ── 追加（唯一写接口）──
    def append(self, actor: Any, action: Any, decided_at: Any,
               policy_decision: Any, parent_id: Optional[str] = None,
               ticket_id: Optional[str] = None,
               detail: Optional[Mapping[str, Any]] = None) -> AuditEntry:
        """追加一条记录；校验全部通过后才真正入库（失败不消耗 seq）。"""
        seq = self._seq + 1
        entry = AuditEntry(
            entry_id="at-%06d" % seq,
            seq=seq,
            actor=actor,
            action=action,
            decided_at=decided_at,
            policy_decision=policy_decision,
            parent_id=parent_id,
            ticket_id=ticket_id,
            detail={} if detail is None else detail,
        )
        self._check_parent_chain(entry)
        self._entries.append(entry)
        self._by_id[entry.entry_id] = entry
        self._seq = seq
        return entry

    def _check_parent_chain(self, entry: AuditEntry) -> None:
        """新条目只能指向已存在的父；顺链上溯做一次防御性环检测。"""
        parent_id = entry.parent_id
        if parent_id is None:
            return
        if parent_id not in self._by_id:
            raise DanglingParentError(entry.entry_id, parent_id)
        seen: List[str] = []
        cursor: Optional[str] = parent_id
        while cursor is not None:
            if cursor in seen:
                raise ChainCycleError(cursor, tuple(seen + [cursor]))
            seen.append(cursor)
            node = self._by_id.get(cursor)
            cursor = None if node is None else node.parent_id

    # ── 只读访问 ──
    def entries(self) -> Tuple[AuditEntry, ...]:
        """按写入顺序交还历史快照（元组；调用方拿不到可变列表）。"""
        return tuple(self._entries)

    def get(self, entry_id: str) -> Optional[AuditEntry]:
        """按 id 取条目；不存在返回 ``None``（不抛错）。"""
        return self._by_id.get(entry_id)

    def replay(self) -> Tuple[AuditEntry, ...]:
        """按 ``(decided_at, seq)`` 升序重放；同一时刻按写入序号。"""
        return tuple(sorted(self._entries,
                            key=lambda item: (item.decided_at, item.seq)))

    def check(self) -> None:
        """对当前全部条目做一次完整因果链校验（含跨条目的环）。"""
        check_chain(self._entries)

    @classmethod
    def from_entries(cls, entries: Iterable[AuditEntry],
                     redactor: Optional[Callable[[str, Any], Any]] = None
                     ) -> "AuditTrace":
        """从已有序条目重建轨迹（模拟「从日志恢复」）；非法链直接拒绝。

        入参顺序**无语义**：先按 ``seq`` 排序再校验，因此乱序输入与顺序
        输入得到同一条轨迹、同一份摘要；调用方不需要自己排好。

        ``seq`` 必须唯一：重复的 ``seq`` 会让 :func:`check_chain` 抛
        :class:`TraceConfigError`（``message_key`` 为
        ``core.audit_trace.error.bad_field``，``field == "seq"``），与入参
        顺序无关。所以「乱序输入摘要不变」靠的是唯一性，**不是** ``sorted``
        的稳定排序：不存在两条同 ``seq`` 记录靠入参先后决定摘要的缝隙。
        """
        trace = cls(redactor=redactor)
        items = list(entries)
        for item in items:
            if not isinstance(item, AuditEntry):
                raise TraceConfigError("entries", item, "AuditEntry instances")
        items.sort(key=lambda item: item.seq)
        check_chain(items)
        for item in items:
            trace._entries.append(item)
            trace._by_id[item.entry_id] = item
            if item.seq > trace._seq:
                trace._seq = item.seq
        return trace

    # ── 脱敏与输出 ──
    def redact(self, field_name: str, value: Any) -> Any:
        """调用当前脱敏钩子（默认 :func:`default_redact`）。"""
        return self._redact(field_name, value)

    def render(self, entries: Iterable[AuditEntry]) -> str:
        """把给定条目渲染成稳定 JSON 文本（键排序、无多余空白）。"""
        return _canonical_json([self._record(item) for item in entries])

    def dumps(self) -> str:
        """按写入顺序输出脱敏后的 JSON 文本。"""
        return self.render(self._entries)

    def digest(self) -> str:
        """整条轨迹的 SHA-256（hex）：输入面是「按 ``seq`` 排序的记录集合」。

        这是**承诺**而非巧合：内部先按 ``seq`` 升序规范化，再对每条的
        :meth:`_record` 做 canonical JSON + sha256。因此：

        * 与构造顺序无关——``from_entries`` 乱序输入与顺序 ``append`` 得到
          同一批记录时摘要相同（``seq`` 是记录身份的一部分，重复会被拒绝）；
        * 条目内容、脱敏结果或 ``seq`` 任一变化都会改变摘要；
        * 已按 ``seq`` 写入时，``digest()`` 等于对 :meth:`dumps` 文本取
          sha256（二者共用同一 canonical 写法）。
        """
        ordered = sorted(self._entries, key=lambda item: item.seq)
        return payload_digest([self._record(item) for item in ordered])

    def _record(self, entry: AuditEntry) -> Dict[str, Any]:
        """单条条目的输出字典；``detail`` 走脱敏钩子。"""
        return {
            "entry_id": entry.entry_id,
            "seq": entry.seq,
            "actor": entry.actor,
            "action": entry.action,
            "decided_at": entry.decided_at,
            "policy_decision": entry.policy_decision,
            "parent_id": entry.parent_id,
            "ticket_id": entry.ticket_id,
            "detail": _redact_tree(self._redact, entry.detail, "detail"),
        }


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*.py）────────
#: 本批不改语种文件；``MESSAGE_KEYS`` 与下表 key 一一对应，10 语种齐全。
#: 占位符名称跨语种一致（测试按占位符集合逐语种校验）。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.audit_trace.error.missing_ticket": {
        "zh": "审计轨迹缺少票据：actor={actor} 的动作 {action} 声明了需要审批，却拿到空票据（ticket_id=''）",
        "en": "audit trace is missing a ticket: action {action} by actor {actor} declared an approval requirement but supplied an empty ticket (ticket_id='')",
        "ja": "監査トレースにチケットがありません：actor={actor} の操作 {action} は承認が必要と宣言されましたが、空のチケット（ticket_id=''）が渡されました",
        "ko": "감사 추적에 티켓이 없습니다: actor={actor}의 작업 {action}이 승인이 필요하다고 선언했지만 빈 티켓(ticket_id='')이 전달되었습니다",
        "es": "falta una entrada en el rastro de auditoría: la acción {action} del actor {actor} declaró requerir aprobación pero recibió una entrada vacía (ticket_id='')",
        "fr": "le ticket manque dans la trace d'audit : l'action {action} de l'acteur {actor} a déclaré nécessiter une approbation mais a reçu un ticket vide (ticket_id='')",
        "de": "im Audit-Trace fehlt ein Ticket: Aktion {action} von Akteur {actor} verlangte eine Genehmigung, erhielt aber ein leeres Ticket (ticket_id='')",
        "ru": "в журнале аудита отсутствует билет: действие {action} актора {actor} требовало согласования, но передан пустой билет (ticket_id='')",
        "pt": "falta um ticket no rastro de auditoria: a ação {action} do ator {actor} exigia aprovação, mas recebeu um ticket vazio (ticket_id='')",
        "zh-TW": "審計軌跡缺少票據：actor={actor} 的動作 {action} 宣告需要審批，卻拿到空票據（ticket_id=''）",
    },
    "core.audit_trace.error.dangling_parent": {
        "zh": "因果链断在 {position}：父条目 {parent} 不存在（悬空父）",
        "en": "causal chain breaks at {position}: parent entry {parent} does not exist (dangling parent)",
        "ja": "因果チェーンが {position} で途切れています：親エントリ {parent} が存在しません（宙ぶらりんの親）",
        "ko": "인과 체인이 {position}에서 끊어졌습니다: 부모 항목 {parent}이 존재하지 않습니다(끊긴 부모)",
        "es": "la cadena causal se rompe en {position}: la entrada padre {parent} no existe (padre colgante)",
        "fr": "la chaîne causale se rompt à {position} : l'entrée parente {parent} n'existe pas (parent orphelin)",
        "de": "die Kausalkette bricht bei {position}: Elterneintrag {parent} existiert nicht (verwaister Parent)",
        "ru": "причинная цепочка обрывается в {position}: родительская запись {parent} не существует (висячий родитель)",
        "pt": "a cadeia causal quebra em {position}: a entrada pai {parent} não existe (pai órfão)",
        "zh-TW": "因果鏈斷在 {position}：父條目 {parent} 不存在（懸空父）",
    },
    "core.audit_trace.error.cycle": {
        "zh": "因果链在 {position} 处成环：{path}",
        "en": "causal chain forms a cycle at {position}: {path}",
        "ja": "因果チェーンが {position} で循環しています：{path}",
        "ko": "인과 체인이 {position}에서 순환합니다: {path}",
        "es": "la cadena causal forma un ciclo en {position}: {path}",
        "fr": "la chaîne causale forme un cycle à {position} : {path}",
        "de": "die Kausalkette bildet bei {position} einen Zyklus: {path}",
        "ru": "причинная цепочка образует цикл в {position}: {path}",
        "pt": "a cadeia causal forma um ciclo em {position}: {path}",
        "zh-TW": "因果鏈在 {position} 處成環：{path}",
    },
    "core.audit_trace.error.bad_field": {
        "zh": "审计轨迹字段 {field} 非法：{value}（期望 {expectation}）",
        "en": "invalid audit trace field {field}: {value} (expected {expectation})",
        "ja": "監査トレースの項目 {field} が不正です：{value}（期待値 {expectation}）",
        "ko": "감사 추적 필드 {field}가 잘못되었습니다: {value} (기대값 {expectation})",
        "es": "campo {field} del rastro de auditoría no válido: {value} (se esperaba {expectation})",
        "fr": "champ {field} de la trace d'audit invalide : {value} (attendu {expectation})",
        "de": "ungültiges Feld {field} im Audit-Trace: {value} (erwartet {expectation})",
        "ru": "недопустимое поле {field} в журнале аудита: {value} (ожидалось {expectation})",
        "pt": "campo {field} do rastro de auditoria inválido: {value} (esperado {expectation})",
        "zh-TW": "審計軌跡欄位 {field} 非法：{value}（期望 {expectation}）",
    },
}
