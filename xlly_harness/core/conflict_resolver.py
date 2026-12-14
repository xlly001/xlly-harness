# -*- coding: utf-8 -*-
"""冲突裁决：两台设备改了同一份东西，最后听谁的。

定位
----
纯内存、纯标准库的**裁决库**。调用方把同一 key 上各设备提交的
:class:`Revision` 交进来，模块只回答一个三态结论：

``NO_CONFLICT``   有唯一可取的版本，可以直接用（不需要人）；
``AUTO_MERGED``   调用方**显式**声明了 ``policy="last_write_wins"``，按策略裁决；
``NEEDS_HUMAN``   真冲突，必须把人叫来——结果里带两边**完整原值**。

模块不落盘、不联网、不读时钟、不判断操作系统，也不 import ``time`` /
``os``。``now`` 这种参数一个都不存在，所以「墙钟回拨」在本模块里连入口
都没有。

一、禁止静默 last-write-wins
----------------------------
同一条记录两边都有改动、且内容不同，**默认结论至少是 ``NEEDS_HUMAN``**。
只有调用方显式传 ``policy="last_write_wins"``（别名 ``"lww"``）才允许出
``AUTO_MERGED``，且结果里同时标明：

* ``policy == "last_write_wins"``；
* ``decided_by == "last_write_wins"``；
* ``content_merged is False`` —— 这是**策略裁决，不是内容合并**。

把「沉默」当成「允许覆盖」是分布式最贵的 bug：它会安静地丢掉一边的改动，
事后无法从结果里看出丢过东西。本模块因此把策略做成显式开关，默认关闭。

唯一的例外是**版本向量相同却内容不同**（``cause="equal_version"``）：这种
情况下 LWW 也不介入，仍判 ``NEEDS_HUMAN``。这不是「契约说至少要问人」，而
是语义层面的必然：``equal_version`` 不属冲突，属**数据完整性问题**：版本
号相同而内容不同，意味着版本元数据已不可信。任何自动策略（含 LWW）都不介
入，否则会把「元数据错误」伪装成「正常覆盖」。LWW 在这里一定会错，是因为
它要在两个都声称「我是第 5 版」的写入里挑一个，等于用顺序掩盖真相。

二、因果判定只用版本向量
------------------------
版本向量是 ``dict[str, int]``（设备 id → 计数器）。三条判定：

1. ``a`` 在每个设备上都 ``>= b`` 且至少一个 ``>`` → ``a`` 严格支配 ``b``，
   取 ``a``，结论 ``NO_CONFLICT``；
2. 互不支配（各有一处更大）→ 真冲突 ``NEEDS_HUMAN``；
3. 向量完全相同但值不同 → ``NEEDS_HUMAN``，原因单列为
   ``equal_version_diverged``，``cause="equal_version"``；此时**即使显式
   声明 LWW 也不改变结论**。

第 3 条要单列，是因为它和「互不支配」不是同一种错：互不支配说明两边确实
各写了一次，是**并发语义**；相同向量却是**因果上同一时刻**，内容却不同——
版本元数据自相矛盾（有人算错版本号，或中间被篡改）。用「顺序」掩盖它，等
于把**数据完整性事故**伪装成排序问题，事后没人会去查那台设备。

**不用墙钟**：墙钟会回拨，跨设备也不可比（时钟漂移、时区、NTP 跳变）。本
模块里没有任何时间比较，排序与摘要只依赖版本向量、设备 id 与内容本身。

三、``None`` 与缺失
-------------------
``Revision.value is None`` 表示「这台设备**删掉了**」——它是一次删除操作，
参与因果比较，可以支配别人的写入，也可以被别人支配。

「这台设备没有这条记录」不是操作，用**不提供该参与方**表示（单对比较时
传 ``None`` 作为整侧）：不参与因果比较，结论是 ``NO_CONFLICT``，原因
``single_side``。两者必须成对断言，不能被 ``None`` 一个值兼任。

四、多方冲突
------------
``resolve()`` 要求参与者是 2 个及以上的 :class:`Revision`；少于 2 个返回
``invalid_input``——没有第二方就谈不上冲突，不假装做了工作。多方先两两
比较再聚合：

* 任一对称 ``NEEDS_HUMAN`` → 总体 ``NEEDS_HUMAN``；
* 冲突对方集合保持 ``frozenset`` 类型（调用方可能要做集合运算），确定性
  来自**元组顺序**：按 ``tuple(sorted(pair))`` 排序，跨输入顺序稳定；
* ``frozenset`` 的 ``repr()`` 顺序依赖哈希随机化，跨进程可能不同，**不得**
  直接拿 ``repr`` 当序列化。需要字节稳定输出时用 :func:`canonical_conflicts`
  （返回有序 ``tuple[tuple[str, ...], ...]``）；``evidence["conflict_pairs"]``
  已是该有序形式；
* 所有对都无冲突 → 总体 ``NO_CONFLICT``，取「不被任何人支配」的那一个
  （并列时按设备 id 取字典序最小，纯为确定性）。

五、合并失败要给原文
--------------------
``NEEDS_HUMAN`` 的结果必须能原样交回给人和工具：``left`` / ``right`` 是
完整的 :class:`Revision`，``.value`` 是**调用方传进来的那个对象**（不做
摘要、不做截断、不替换成哈希），``.device`` / ``.version`` 一并保留。
摘要只进 ``evidence``（``hashlib.sha256``），用于日志比对，不能替代原文。

``left``/``right`` 是调用方传入对象的**引用**，不是快照。``evidence`` 中的
摘要基于决议时刻的内容计算。决议返回后调用方不得修改这两个对象；若需保留
决议时刻的内容，请自行深拷贝。否则审计时会看到「摘要对不上原文」，而那个
bug 并不存在——它只是共享引用被后来改写了。

六、纪律
--------
* 不用内置 ``hash()`` 做任何键；需要摘要一律 ``hashlib.sha256``；
* 不 import ``time`` / ``os`` / 任何网络库；
* 零第三方依赖；单文件 ≤1200 行、单函数 ≤120 行、不用 ``round()``；
* 文本只出 i18n key，词条块见 :data:`I18N_ENTRIES`（10 语种，占位符一致）。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple

__all__ = [
    "SCHEMA",
    "OUTCOME_NO_CONFLICT",
    "OUTCOME_AUTO_MERGED",
    "OUTCOME_NEEDS_HUMAN",
    "OUTCOMES",
    "REASON_IDENTICAL",
    "REASON_CAUSALLY_SUPERSEDED",
    "REASON_CONCURRENT_DIVERGED",
    "REASON_EQUAL_VERSION_DIVERGED",
    "REASON_LWW_APPLIED",
    "REASON_SINGLE_SIDE",
    "REASON_INVALID_INPUT",
    "REASON_INVALID_POLICY",
    "REASON_CODES",
    "CAUSE_NONE",
    "CAUSE_CONCURRENT",
    "CAUSE_EQUAL_VERSION",
    "POLICY_NONE",
    "POLICY_LWW",
    "LANG_KEYS",
    "I18N_ENTRIES",
    "ConflictInputError",
    "Revision",
    "Resolution",
    "resolve_pair",
    "resolve",
    "canonical_conflicts",
    "content_digest",
    "format_message",
]

#: 裁决口径标识（进 ``evidence`` 自证用，不参与因果比较）。
SCHEMA = "xlly.conflict_resolver/1"

# ── 三态结论：只允许这三个进 Resolution.outcome ────────────────────
OUTCOME_NO_CONFLICT = "no_conflict"
OUTCOME_AUTO_MERGED = "auto_merged"
OUTCOME_NEEDS_HUMAN = "needs_human"

#: 无法判定不是第四种结论：``ok=False`` 且 ``outcome=None``（没有结论），
#: 用 ``reason="invalid_input"`` 表达「为什么没有结论」。把 ``outcome`` 填成
#: ``""`` 会让「没有结论」与「结论是空字符串」混成一件事。
OUTCOME_INVALID = None
OUTCOMES = (OUTCOME_NO_CONFLICT, OUTCOME_AUTO_MERGED, OUTCOME_NEEDS_HUMAN)

# ── 稳定机器码：可断言、可写日志 ─────────────────────────────────
REASON_IDENTICAL = "identical"
REASON_CAUSALLY_SUPERSEDED = "causally_superseded"
REASON_CONCURRENT_DIVERGED = "concurrent_diverged"
REASON_EQUAL_VERSION_DIVERGED = "equal_version_diverged"
REASON_LWW_APPLIED = "lww_applied"
REASON_SINGLE_SIDE = "single_side"
REASON_INVALID_INPUT = "invalid_input"
REASON_INVALID_POLICY = "invalid_policy"

REASON_CODES = (
    REASON_IDENTICAL,
    REASON_CAUSALLY_SUPERSEDED,
    REASON_CONCURRENT_DIVERGED,
    REASON_EQUAL_VERSION_DIVERGED,
    REASON_LWW_APPLIED,
    REASON_SINGLE_SIDE,
    REASON_INVALID_INPUT,
    REASON_INVALID_POLICY,
)

# ── 冲突成因：把「互不支配」和「向量相同」分开，禁止用顺序掩盖 ──
CAUSE_NONE = ""
CAUSE_CONCURRENT = "concurrent"
CAUSE_EQUAL_VERSION = "equal_version"

# ── 策略：默认无策略，LWW 必须显式声明 ───────────────────────────
POLICY_NONE = ""
POLICY_LWW = "last_write_wins"
_POLICY_ALIASES = {
    "": POLICY_NONE,
    "none": POLICY_NONE,
    "last_write_wins": POLICY_LWW,
    "lww": POLICY_LWW,
}

#: 「整侧没传」的独立哨兵。不能用 ``None`` 兼任：``None`` 已经表示「整侧
#: 没有这条记录」（无操作）。删除是第三件事，由 ``Revision.value=None``
#: 表达，因为删除必须携带 ``device`` 与 ``version`` 才能参与因果比较。
#: 用哨兵而不是默认 ``None`` 还保证了 ``resolve_pair(left=X)`` 与
#: ``resolve_pair(left=X, right=None)`` 可区分，关键字调用同样有效。
_MISSING = object()

#: 语种键与 ``xlly_harness/i18n.py`` 的 ``LANGS`` 一致（含 ``zh-TW``）。
LANG_KEYS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

_MESSAGE_KEYS = {
    REASON_IDENTICAL: "core.conflict_resolver.reason.identical",
    REASON_CAUSALLY_SUPERSEDED:
        "core.conflict_resolver.reason.causally_superseded",
    REASON_CONCURRENT_DIVERGED:
        "core.conflict_resolver.reason.concurrent_diverged",
    REASON_EQUAL_VERSION_DIVERGED:
        "core.conflict_resolver.reason.equal_version_diverged",
    REASON_LWW_APPLIED: "core.conflict_resolver.reason.lww_applied",
    REASON_SINGLE_SIDE: "core.conflict_resolver.reason.single_side",
    REASON_INVALID_INPUT: "core.conflict_resolver.reason.invalid_input",
    REASON_INVALID_POLICY: "core.conflict_resolver.reason.invalid_policy",
}

#: 结果级 ``message_key`` 直接复用 reason 的 key：一个结论一个 key，
#: 渲染方不需要再按 ``outcome`` 做二次映射（避免两套映射漂移）。


class ConflictInputError(ValueError):
    """类型级输入错误：只带机器码与原始值，不拼自然语言句子。

    只在直接构造 :class:`Revision` 时抛出；``resolve()`` / ``resolve_pair()``
    的公开边界把同类问题折成 ``outcome=invalid_input`` 的结构化结果，
    不让异常穿过调用边界。
    """

    def __init__(self, reason: str, value: Any = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.value = value

    def __str__(self) -> str:  # pragma: no cover - 仅调试输出
        return "%s: %r" % (self.reason, self.value)


# ── 入参校验：不抛异常，返回稳定错误码 ───────────────────────────
def _device_error(value: Any) -> str:
    """设备 id：非空 ``str``。空串会把「未知设备」混进向量键里。"""
    if isinstance(value, str) and value.strip():
        return ""
    return "bad_device"


def _int_error(field_name: str, value: Any) -> str:
    """计数器：必须是 ``int`` 且拒绝 ``bool``（``True`` 会冒充 1）。"""
    if isinstance(value, bool) or not isinstance(value, int):
        return "bad_" + field_name
    if value < 0:
        return "bad_" + field_name
    return ""


def _version_error(version: Any) -> str:
    """版本向量：``Mapping``，键为非空 ``str``，值为非负 ``int``（非 bool）。"""
    if not isinstance(version, Mapping):
        return "bad_version"
    if not version:
        return "bad_version"
    for name, counter in version.items():
        if _device_error(name):
            return "bad_version"
        if _int_error("version_counter", counter):
            return "bad_version"
    return ""


def _normalize_version(version: Any) -> Dict[str, int]:
    """校验并复制成普通 ``dict``，按设备 id 排序插入（确定性快照）。"""
    if _version_error(version):
        raise ConflictInputError("bad_version", version)
    return {name: int(version[name]) for name in sorted(version)}


def _normalize_policy(policy: Any) -> str:
    """策略只接受 ``None`` / ``""`` / ``last_write_wins``（别名 ``lww``）。"""
    if policy is None:
        return POLICY_NONE
    if isinstance(policy, str):
        return _POLICY_ALIASES.get(policy.strip().lower(), "")
    return ""


# ── 内容规范化与摘要 ─────────────────────────────────────────────
def _canonical(value: Any, depth: int = 0) -> str:
    """把值编码成带类型标签的确定性文本（用于内容比较与摘要）。

    带类型标签是刻意的：``1 == True`` 在 Python 里为真，但它们是不同的值，
    直接 ``==`` 会把「写 1」和「写 true」当成同一份内容，正好掩盖冲突。
    """
    if depth > 32:
        return "depth-limit:" + type(value).__name__
    if value is None:
        return "nil"
    if value is True:
        return "bool:1"
    if value is False:
        return "bool:0"
    if isinstance(value, int):
        return "int:%d" % int(value)
    if isinstance(value, float):
        return "float:" + repr(float(value))
    if isinstance(value, str):
        return "str:%d:%s" % (len(value), value)
    if isinstance(value, (bytes, bytearray)):
        return "bytes:%d:%s" % (len(value), bytes(value).hex())
    if isinstance(value, Mapping):
        items: List[str] = []
        for name in value.keys():
            if not isinstance(name, str):
                return ("map-nonstr:" + type(value).__name__ + ":"
                        + repr(sorted(map(repr, value.keys()))))
            items.append("%s=%s" % (
                _canonical(name, depth + 1), _canonical(value[name], depth + 1)))
        items.sort()
        return "map{" + ",".join(items) + "}"
    if isinstance(value, (list, tuple)):
        return "list[" + ",".join(
            _canonical(item, depth + 1) for item in value) + "]"
    return "repr:%s:%s" % (type(value).__name__, repr(value))


def _same_content(left: Any, right: Any) -> bool:
    """内容是否相同（按规范化文本比较，不让 ``1 == True`` 混过去）。"""
    return _canonical(left) == _canonical(right)


def content_digest(value: Any) -> str:
    """内容摘要（``hashlib.sha256``）；只进 ``evidence``，**不能替代原文**。"""
    return hashlib.sha256(
        _canonical(value).encode("utf-8", "surrogatepass")).hexdigest()


def canonical_conflicts(conflicts: Any) -> Tuple[Tuple[str, ...], ...]:
    """把冲突对方集合序列化成字节稳定形式（有序 tuple 的 tuple）。

    元素类型仍是 ``frozenset``，但 ``repr(frozenset)`` 的顺序依赖哈希随机化，
    跨进程不可复现；需要写入日志、比对或落盘时一律走本函数。空值/``None``
    返回空 tuple，避免调用方为「没有冲突」单独分支。
    """
    if not conflicts:
        return ()
    pairs = [tuple(sorted(pair)) for pair in conflicts]
    return tuple(sorted(pairs))


# ── 版本向量判定 ─────────────────────────────────────────────────
def _counter(vector: Mapping[str, int], device: str) -> int:
    """缺项按 0 处理：没见过的设备这一笔不算它写过。"""
    return int(vector.get(device, 0))


def _dominates(later: Mapping[str, int], earlier: Mapping[str, int]) -> bool:
    """``later`` 是否严格支配 ``earlier``（每个设备都 >=，且至少一个大）。"""
    devices = set(later) | set(earlier)
    greater = False
    for device in devices:
        a = _counter(later, device)
        b = _counter(earlier, device)
        if a < b:
            return False
        if a > b:
            greater = True
    return greater


def _equal_versions(left: Mapping[str, int],
                    right: Mapping[str, int]) -> bool:
    """向量是否完全相同（缺项视作 0，``{"a":1}`` 与 ``{"a":1,"b":0}`` 相同）。"""
    devices = set(left) | set(right)
    return all(_counter(left, d) == _counter(right, d) for d in devices)


def _lww_key(revision: "Revision") -> Tuple[int, int, str]:
    """LWW 的确定性裁决键：计数器总和 → 最大计数器 → 设备 id。

    这不是墙钟，也不假装是：没有可信的写入顺序时，本模块只保证**同一输入
    永远得到同一结果**。结果是 ``AUTO_MERGED`` 且 ``content_merged=False``，
    调用方从结果就能看出「这不是内容合并」。
    """
    counters = sorted(int(item) for item in revision.version.values())
    total = sum(counters)
    largest = counters[-1] if counters else 0
    return (total, largest, revision.device)


# ── 参与方：一台设备对某个 key 的一次提交 ────────────────────────
@dataclass(frozen=True)
class Revision:
    """一台设备对同一 key 的一次提交。

    ``value is None`` 表示**这台设备删掉了**（一次删除操作，参与因果比较）；
    「这台设备没有这条记录」不是操作，用不提供该参与方表示——两者不能混。

    ``version`` 是版本向量 ``{device_id: counter}``，构造时校验并复制成按
    设备 id 排序的普通 ``dict``；原对象之后被改也不影响已构造的
    :class:`Revision`。
    """

    device: str
    version: Mapping[str, int]
    value: Any = None

    def __post_init__(self) -> None:
        err = _device_error(self.device)
        if err:
            raise ConflictInputError(err, self.device)
        err = _version_error(self.version)
        if err:
            raise ConflictInputError(err, self.version)
        object.__setattr__(self, "version", _normalize_version(self.version))

    @property
    def is_deleted(self) -> bool:
        """这次提交是不是删除（``value is None``）。"""
        return self.value is None

    def to_dict(self) -> Dict[str, Any]:
        """只含元数据的字典（**不含** ``value`` 正文）。

        正文可能很大或不可序列化，日志与 evidence 里只放元数据与摘要；
        要原文请直接读 :attr:`value`。
        """
        return {
            "device": self.device,
            "version": dict(sorted(self.version.items())),
            "deleted": self.is_deleted,
        }


# ── 结论 ─────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Resolution:
    """一次裁决的冻结结论。

    ``outcome`` 只有两种形态：三态之一（见 :data:`OUTCOMES`），或 ``None``
    （无法判定，此时 ``ok=False``、``reason`` 说明原因、``policy`` / ``cause``
    也为 ``None``）。**不用空字符串表达「没有结论」**：``""`` 会被下游当成
    一个有效但取值为空的结论，而 ``None`` 会显式触发分支检查。

    ``left`` / ``right`` 是调用方传入对象的**引用**，不是快照。``evidence``
    中的摘要基于决议时刻的内容计算。决议返回后调用方**不得修改**这两个对象；
    若需保留决议时刻的内容，请自行深拷贝。

    ``cause`` 只区分两种真冲突：``concurrent``（互不支配）与
    ``equal_version``（版本元数据自相矛盾）。``policy`` / ``decided_by`` /
    ``content_merged`` 三个字段一起自证「这次是策略裁决，不是内容合并」。
    """

    ok: bool = True
    outcome: Optional[str] = OUTCOME_NO_CONFLICT
    reason: str = ""
    chosen: Optional[Revision] = None
    left: Optional[Revision] = None
    right: Optional[Revision] = None
    conflicts: Tuple[frozenset, ...] = ()
    lww_pairs: Tuple[frozenset, ...] = ()
    participants: Tuple[Revision, ...] = ()
    policy: Optional[str] = POLICY_NONE
    cause: Optional[str] = CAUSE_NONE
    decided_by: str = ""
    content_merged: bool = False
    message_key: str = ""
    message_params: Mapping[str, Any] = field(default_factory=dict)
    evidence: Mapping[str, Any] = field(default_factory=dict)

    @property
    def needs_human(self) -> bool:
        """是否必须叫人（``NEEDS_HUMAN``）。"""
        return self.outcome == OUTCOME_NEEDS_HUMAN

    @property
    def is_lww(self) -> bool:
        """是否由 LWW 策略裁决（不是内容合并）。"""
        return self.decided_by == POLICY_LWW

    @property
    def left_value(self) -> Any:
        """左边完整原值（``left`` 为 ``None`` 时也是 ``None``）。"""
        return None if self.left is None else self.left.value

    @property
    def right_value(self) -> Any:
        """右边完整原值（``right`` 为 ``None`` 时也是 ``None``）。"""
        return None if self.right is None else self.right.value


def _invalid(reason: str, detail: Any, params: Mapping[str, Any]) -> Resolution:
    """组装「无法判定」的结果。

    ``ok=False``、``outcome=None``（没有结论）、``policy=None``、
    ``cause=None``：不留下任何会被误读成「已判定」的字段值。
    """
    return Resolution(
        ok=False,
        outcome=None,
        reason=reason,
        policy=None,
        cause=None,
        message_key=_MESSAGE_KEYS.get(reason, _MESSAGE_KEYS[REASON_INVALID_INPUT]),
        message_params=dict(params),
        evidence={"schema": SCHEMA, "invalid_input": repr(detail)},
    )


def _policy_error(policy: Any) -> str:
    """策略校验：``None`` / ``""`` / ``none`` 合法；其余只认 LWW 两个名字。"""
    if policy is None:
        return ""
    if not isinstance(policy, str):
        return REASON_INVALID_POLICY
    if policy.strip().lower() not in _POLICY_ALIASES:
        return REASON_INVALID_POLICY
    return ""


def _evidence(left: Revision, right: Revision,
              pair: frozenset) -> Dict[str, Any]:
    """一对参与方的证据：设备、向量、删除标记、sha256 摘要（不替代原文）。"""
    return {
        "schema": SCHEMA,
        "pair": tuple(sorted(pair)),
        "left_device": left.device,
        "right_device": right.device,
        "left_version": dict(sorted(left.version.items())),
        "right_version": dict(sorted(right.version.items())),
        "left_deleted": left.is_deleted,
        "right_deleted": right.is_deleted,
        "left_digest": content_digest(left.value),
        "right_digest": content_digest(right.value),
    }


def _deletion_evidence(left: Revision, right: Revision) -> Dict[str, Any]:
    """删除与写入相遇时的证据：显式标出哪边是墓碑，避免事后读错方向。"""
    data = _evidence(left, right, frozenset((left.device, right.device)))
    data["deleted_devices"] = tuple(sorted(
        item.device for item in (left, right) if item.is_deleted))
    data["written_devices"] = tuple(sorted(
        item.device for item in (left, right) if not item.is_deleted))
    return data


def _causal(left: Revision, right: Revision, winner: Revision,
            pair: frozenset) -> Resolution:
    """严格支配：取后者，无冲突（墙钟不参与）。"""
    loser = right if winner is left else left
    return Resolution(
        ok=True,
        outcome=OUTCOME_NO_CONFLICT,
        reason=REASON_CAUSALLY_SUPERSEDED,
        chosen=winner,
        left=left,
        right=right,
        cause=CAUSE_NONE,
        message_key=_MESSAGE_KEYS[REASON_CAUSALLY_SUPERSEDED],
        message_params={"winner": winner.device, "loser": loser.device},
        evidence=_evidence(left, right, pair),
    )


def _decide(left: Revision, right: Revision, policy: str) -> Resolution:
    """单对裁决（两个参与方都不是 ``None``，且设备 id 不同）。"""
    pair = frozenset((left.device, right.device))
    if _same_content(left.value, right.value):
        winner = left if _lww_key(left) >= _lww_key(right) else right
        return Resolution(
            ok=True,
            outcome=OUTCOME_NO_CONFLICT,
            reason=REASON_IDENTICAL,
            chosen=winner,
            left=left,
            right=right,
            cause=CAUSE_NONE,
            message_key=_MESSAGE_KEYS[REASON_IDENTICAL],
            message_params={"left": left.device, "right": right.device},
            evidence=_evidence(left, right, pair),
        )
    if _dominates(left.version, right.version):
        return _causal(left, right, left, pair)
    if _dominates(right.version, left.version):
        return _causal(left, right, right, pair)
    if _equal_versions(left.version, right.version):
        # 因果上同时、内容却不同：这里**不允许**任何排序策略介入。
        # LWW 本质是排序策略；对「同时」排序就是用顺序掩盖异常，故即便
        # 显式声明 LWW 也仍然 NEEDS_HUMAN（第 1 条只要求「至少」，不冲突）。
        return Resolution(
            ok=True,
            outcome=OUTCOME_NEEDS_HUMAN,
            reason=REASON_EQUAL_VERSION_DIVERGED,
            chosen=None,
            left=left,
            right=right,
            conflicts=(pair,),
            policy=POLICY_NONE,
            cause=CAUSE_EQUAL_VERSION,
            message_key=_MESSAGE_KEYS[REASON_EQUAL_VERSION_DIVERGED],
            message_params={"left": left.device, "right": right.device},
            evidence=_deletion_evidence(left, right),
        )
    if policy == POLICY_LWW:
        winner = left if _lww_key(left) > _lww_key(right) else right
        return Resolution(
            ok=True,
            outcome=OUTCOME_AUTO_MERGED,
            reason=REASON_LWW_APPLIED,
            chosen=winner,
            left=left,
            right=right,
            lww_pairs=(pair,),
            policy=POLICY_LWW,
            cause=CAUSE_CONCURRENT,
            decided_by=POLICY_LWW,
            content_merged=False,
            message_key=_MESSAGE_KEYS[REASON_LWW_APPLIED],
            message_params={"left": left.device, "right": right.device},
            evidence=_evidence(left, right, pair),
        )
    return Resolution(
        ok=True,
        outcome=OUTCOME_NEEDS_HUMAN,
        reason=REASON_CONCURRENT_DIVERGED,
        chosen=None,
        left=left,
        right=right,
        conflicts=(pair,),
        cause=CAUSE_CONCURRENT,
        message_key=_MESSAGE_KEYS[REASON_CONCURRENT_DIVERGED],
        message_params={"left": left.device, "right": right.device},
        evidence=_deletion_evidence(left, right),
    )


def _single_side(present: Revision, left: Optional[Revision],
                 right: Optional[Revision]) -> Resolution:
    """只有一边有提交：另一边没有操作，不构成冲突。"""
    return Resolution(
        ok=True,
        outcome=OUTCOME_NO_CONFLICT,
        reason=REASON_SINGLE_SIDE,
        chosen=present,
        left=left,
        right=right,
        cause=CAUSE_NONE,
        message_key=_MESSAGE_KEYS[REASON_SINGLE_SIDE],
        message_params={"present": present.device},
        evidence={
            "schema": SCHEMA,
            "present_device": present.device,
            "absent_sides": 1,
            "digest": content_digest(present.value),
        },
    )


def _pair_sort_key(pair: frozenset) -> Tuple[str, ...]:
    """``frozenset`` 的确定性排序键：比分内容，不比插入顺序。"""
    return tuple(sorted(pair))


def resolve_pair(left: Any = _MISSING, right: Any = _MISSING,
                 policy: Any = None) -> Resolution:
    """两方裁决。

    入参有三层含义，靠类型与哨兵分开，不靠位置猜：

    * ``Revision`` —— 该侧真实提交；删除用 ``Revision.value=None`` 表达，
      因为删除必须带 ``device`` / ``version`` 才能参与因果比较；
    * ``None`` —— 该侧**没有这条记录**（没有操作），不参与因果比较；
    * **不传**（默认 ``_MISSING``）—— 调用缺参数，属 ``invalid_input``，
      不是「没有操作」。``resolve_pair(left=X)`` 与
      ``resolve_pair(left=X, right=None)`` 因此结论不同，关键字调用也成立。

    两边都给 ``None`` 属于无效输入；两侧设备 id 相同也属于无效输入。
    ``policy="last_write_wins"`` 必须显式声明；声明前默认 ``NEEDS_HUMAN``。
    """
    if left is _MISSING or right is _MISSING:
        missing = "left" if left is _MISSING else "right"
        return _invalid(REASON_INVALID_INPUT, None,
                        {"detail": missing + " side was not provided"})
    err = _policy_error(policy)
    if err:
        return _invalid(REASON_INVALID_POLICY, policy, {"policy": repr(policy)})
    for side, name in ((left, "left"), (right, "right")):
        if side is not None and not isinstance(side, Revision):
            return _invalid(REASON_INVALID_INPUT, side,
                            {"detail": name + " must be Revision or None"})
    if left is None and right is None:
        return _invalid(REASON_INVALID_INPUT, None,
                        {"detail": "both sides are absent: no operation to judge"})
    if left is None:
        return _single_side(right, left, right)
    if right is None:
        return _single_side(left, left, right)
    if left.device == right.device:
        return _invalid(REASON_INVALID_INPUT, left.device,
                        {"detail": "same device on both sides: " + left.device})
    return _decide(left, right, _normalize_policy(policy))


def _pick_winner(participants: Tuple[Revision, ...]) -> Revision:
    """无冲突时取「不被任何人严格支配」的那个；并列按设备 id 兜底。"""
    pool = [item for item in participants
            if not any(other is not item and _dominates(other.version,
                                                         item.version)
                       for other in participants)]
    if not pool:
        pool = list(participants)
    return max(pool, key=_lww_key)


def _needs_human_result(need: List[Resolution],
                        participants: Tuple[Revision, ...],
                        policy: str) -> Resolution:
    """多方聚合：所有冲突对按设备名字典序输出，首对作为 ``left`` / ``right``。"""
    ordered = sorted(need, key=lambda item: _pair_sort_key(item.conflicts[0]))
    conflicts = tuple(item.conflicts[0] for item in ordered)
    first = ordered[0]
    return Resolution(
        ok=True,
        outcome=OUTCOME_NEEDS_HUMAN,
        reason=first.reason,
        chosen=None,
        left=first.left,
        right=first.right,
        conflicts=conflicts,
        participants=participants,
        policy=policy,
        cause=first.cause,
        message_key=_MESSAGE_KEYS[first.reason],
        message_params={
            "conflicts": len(conflicts),
            "left": first.left.device,
            "right": first.right.device,
        },
        evidence={
            "schema": SCHEMA,
            "conflict_pairs": [list(pair)
                               for pair in canonical_conflicts(conflicts)],
            "participant_devices": [item.device for item in participants],
        },
    )


def resolve(participants: Any, policy: Any = None) -> Resolution:
    """多方裁决：两两比较后聚合，冲突对方集合用 ``frozenset`` 排序输出。

    ``participants`` 少于 2 个返回 ``invalid_input``——没有第二方就谈不上
    冲突，不假装做了工作。
    """
    err = _policy_error(policy)
    if err:
        return _invalid(REASON_INVALID_POLICY, policy, {"policy": repr(policy)})
    if not isinstance(participants, (list, tuple)):
        return _invalid(REASON_INVALID_INPUT, participants,
                        {"detail": "participants must be a list or tuple"})
    for item in participants:
        if not isinstance(item, Revision):
            return _invalid(REASON_INVALID_INPUT, item,
                            {"detail": "participants must all be Revision"})
    if len(participants) < 2:
        return _invalid(REASON_INVALID_INPUT, len(participants),
                        {"detail": "participants=%d: nothing to conflict"
                                   % len(participants)})
    devices = [item.device for item in participants]
    if len(set(devices)) != len(devices):
        duplicated = sorted({name for name in devices
                             if devices.count(name) > 1})
        return _invalid(REASON_INVALID_INPUT, duplicated,
                        {"detail": "duplicate device: " + ",".join(duplicated)})

    frozen = tuple(participants)
    need: List[Resolution] = []
    lww: List[Resolution] = []
    plain: List[Resolution] = []
    for index in range(len(frozen)):
        for other in range(index + 1, len(frozen)):
            decision = _decide(frozen[index], frozen[other],
                               _normalize_policy(policy))
            if decision.outcome == OUTCOME_NEEDS_HUMAN:
                need.append(decision)
            elif decision.outcome == OUTCOME_AUTO_MERGED:
                lww.append(decision)
            else:
                plain.append(decision)

    if need:
        return _needs_human_result(need, frozen, POLICY_NONE)
    winner = _pick_winner(frozen)
    if lww:
        lww_pairs = tuple(sorted((item.lww_pairs[0] for item in lww),
                                 key=_pair_sort_key))
        first = lww[0]
        return Resolution(
            ok=True,
            outcome=OUTCOME_AUTO_MERGED,
            reason=REASON_LWW_APPLIED,
            chosen=winner,
            left=first.left,
            right=first.right,
            lww_pairs=lww_pairs,
            participants=frozen,
            policy=POLICY_LWW,
            cause=first.cause,
            decided_by=POLICY_LWW,
            content_merged=False,
            message_key=_MESSAGE_KEYS[REASON_LWW_APPLIED],
            message_params={"left": first.left.device,
                            "right": first.right.device},
            evidence={
                "schema": SCHEMA,
                "lww_pairs": [list(pair)
                              for pair in canonical_conflicts(lww_pairs)],
                "participant_devices": [item.device for item in frozen],
            },
        )
    reason = (REASON_IDENTICAL if all(item.reason == REASON_IDENTICAL
                                      for item in plain)
              else REASON_CAUSALLY_SUPERSEDED)
    first = plain[0]
    return Resolution(
        ok=True,
        outcome=OUTCOME_NO_CONFLICT,
        reason=reason,
        chosen=winner,
        left=first.left,
        right=first.right,
        participants=frozen,
        policy=POLICY_NONE,
        cause=CAUSE_NONE,
        message_key=_MESSAGE_KEYS[reason],
        message_params={"left": first.left.device, "right": first.right.device}
        if reason == REASON_IDENTICAL
        else {"winner": winner.device,
              "loser": (first.right if first.left is winner
                        else first.left).device},
        evidence={
            "schema": SCHEMA,
            "resolved_pairs": len(plain),
            "chosen_device": winner.device,
            "participant_devices": [item.device for item in frozen],
        },
    )


def format_message(msg_key: str, lang: str = "zh", **params: Any) -> str:
    """从 :data:`I18N_ENTRIES` 渲染一条词条（本模块唯一的「出文案」出口）。

    第一个形参故意叫 ``msg_key`` 而不是 ``key``：占位符经常被直接展开成
    关键字参数，若有占位符叫 ``key``，同名形参会触发
    ``TypeError: got multiple values for argument 'key'``。

    找不到词条时返回 ``msg_key`` 本身（机器码，不是自然语言）；找不到语种
    时回退 ``zh``；格式化失败原样返回模板，绝不吞异常再拼一段英文兜底。
    """
    if not isinstance(msg_key, str):
        return ""
    entry = I18N_ENTRIES.get(msg_key)
    if entry is None:
        return msg_key
    template = entry.get(lang) or entry.get("zh") or msg_key
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*.py）────────
#: 本批不改任何 i18n 文件；``message_key`` 与下表 key 一一对应。
#: 占位符名称跨语种必须一致（测试按占位符集合逐语种校验）。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.conflict_resolver.reason.identical": {
        "zh": "{left} 与 {right} 内容完全相同，无需裁决",
        "en": "{left} and {right} hold identical content; no decision needed",
        "ja": "{left} と {right} の内容は同一です。裁定は不要です",
        "ko": "{left}와 {right}의 내용이 동일합니다. 판정이 필요 없습니다",
        "es": "{left} y {right} tienen contenido idéntico; no hace falta decidir",
        "fr": "{left} et {right} ont un contenu identique ; aucune décision nécessaire",
        "de": "{left} und {right} haben identischen Inhalt; keine Entscheidung nötig",
        "ru": "У {left} и {right} одинаковое содержимое; решение не требуется",
        "pt": "{left} e {right} têm conteúdo idêntico; nenhuma decisão necessária",
        "zh-TW": "{left} 與 {right} 內容完全相同，無需裁決",
    },
    "core.conflict_resolver.reason.causally_superseded": {
        "zh": "{winner} 的版本向量严格支配 {loser}，取 {winner}",
        "en": "{winner} causally supersedes {loser}; {winner} wins",
        "ja": "{winner} は {loser} を因果的に支配しています。{winner} を採用します",
        "ko": "{winner}가 {loser}를 인과적으로 지배합니다. {winner}를 채택합니다",
        "es": "{winner} domina causalmente a {loser}; se elige {winner}",
        "fr": "{winner} domine causalement {loser} ; {winner} est retenu",
        "de": "{winner} dominiert {loser} kausal; {winner} gewinnt",
        "ru": "{winner} причинно доминирует над {loser}; выбирается {winner}",
        "pt": "{winner} domina causalmente {loser}; escolhe-se {winner}",
        "zh-TW": "{winner} 的版本向量嚴格支配 {loser}，取 {winner}",
    },
    "core.conflict_resolver.reason.concurrent_diverged": {
        "zh": "{left} 与 {right} 互不支配（并发写入），必须人工裁决",
        "en": "{left} and {right} diverge concurrently; a human must decide",
        "ja": "{left} と {right} は並行して分岐しています。人による裁定が必要です",
        "ko": "{left}와 {right}가 동시에 분기되었습니다. 사람의 판정이 필요합니다",
        "es": "{left} y {right} divergen en paralelo; una persona debe decidir",
        "fr": "{left} et {right} divergent en parallèle ; une décision humaine est requise",
        "de": "{left} und {right} divergieren parallel; ein Mensch muss entscheiden",
        "ru": "{left} и {right} разошлись параллельно; нужно решение человека",
        "pt": "{left} e {right} divergiram em paralelo; uma pessoa deve decidir",
        "zh-TW": "{left} 與 {right} 互不支配（並發寫入），必須人工裁決",
    },
    "core.conflict_resolver.reason.equal_version_diverged": {
        "zh": "{left} 与 {right} 版本向量相同但内容不同（因果上同时），必须人工裁决",
        "en": "{left} and {right} share the same version vector but differ in content; a human must decide",
        "ja": "{left} と {right} はバージョンベクトルが同じなのに内容が異なります。人による裁定が必要です",
        "ko": "{left}와 {right}는 버전 벡터가 같지만 내용이 다릅니다. 사람의 판정이 필요합니다",
        "es": "{left} y {right} tienen el mismo vector de versión pero contenido distinto; una persona debe decidir",
        "fr": "{left} et {right} ont le même vecteur de version mais un contenu différent ; une décision humaine est requise",
        "de": "{left} und {right} haben denselben Versionsvektor, aber anderen Inhalt; ein Mensch muss entscheiden",
        "ru": "У {left} и {right} одинаковый вектор версий, но разное содержимое; нужно решение человека",
        "pt": "{left} e {right} têm o mesmo vetor de versão, mas conteúdos diferentes; uma pessoa deve decidir",
        "zh-TW": "{left} 與 {right} 版本向量相同但內容不同（因果上同時），必須人工裁決",
    },
    "core.conflict_resolver.reason.lww_applied": {
        "zh": "{left} 与 {right} 按 last_write_wins 策略裁决（非内容合并）",
        "en": "{left} and {right} were decided by the last_write_wins policy (not a content merge)",
        "ja": "{left} と {right} は last_write_wins ポリシーで裁定されました（内容のマージではありません）",
        "ko": "{left}와 {right}는 last_write_wins 정책으로 판정되었습니다(내용 병합이 아님)",
        "es": "{left} y {right} se decidieron con la política last_write_wins (no es una fusión de contenido)",
        "fr": "{left} et {right} ont été tranchés par la politique last_write_wins (pas une fusion de contenu)",
        "de": "{left} und {right} wurden durch die last_write_wins-Richtlinie entschieden (keine Inhaltszusammenführung)",
        "ru": "{left} и {right} решены политикой last_write_wins (это не слияние содержимого)",
        "pt": "{left} e {right} foram decididos pela política last_write_wins (não é fusão de conteúdo)",
        "zh-TW": "{left} 與 {right} 按 last_write_wins 策略裁決（非內容合併）",
    },
    "core.conflict_resolver.reason.single_side": {
        "zh": "只有 {present} 有提交，另一侧没有操作，不构成冲突",
        "en": "only {present} submitted a revision; the other side has no operation",
        "ja": "{present} のみが提出しており、もう一方に操作はありません",
        "ko": "{present}만 제출했고 다른 쪽은 작업이 없습니다",
        "es": "solo {present} envió una revisión; el otro lado no tiene operación",
        "fr": "seul {present} a soumis une révision ; l'autre côté n'a aucune opération",
        "de": "nur {present} hat eine Revision eingereicht; die andere Seite hat keine Operation",
        "ru": "только {present} прислал ревизию; у другой стороны нет операции",
        "pt": "apenas {present} enviou uma revisão; o outro lado não tem operação",
        "zh-TW": "只有 {present} 有提交，另一側沒有操作，不構成衝突",
    },
    "core.conflict_resolver.reason.invalid_input": {
        "zh": "输入无效：{detail}",
        "en": "invalid input: {detail}",
        "ja": "入力が無効です: {detail}",
        "ko": "잘못된 입력: {detail}",
        "es": "entrada no válida: {detail}",
        "fr": "entrée invalide : {detail}",
        "de": "ungültige Eingabe: {detail}",
        "ru": "недопустимый ввод: {detail}",
        "pt": "entrada inválida: {detail}",
        "zh-TW": "輸入無效：{detail}",
    },
    "core.conflict_resolver.reason.invalid_policy": {
        "zh": "无法识别的策略 {policy}；只允许显式声明 last_write_wins",
        "en": "unknown policy {policy}; only an explicit last_write_wins is allowed",
        "ja": "不明なポリシー {policy}。明示的な last_write_wins のみ許可されます",
        "ko": "알 수 없는 정책 {policy}. 명시적인 last_write_wins만 허용됩니다",
        "es": "política desconocida {policy}; solo se permite last_write_wins explícito",
        "fr": "politique inconnue {policy} ; seul last_write_wins explicite est autorisé",
        "de": "unbekannte Richtlinie {policy}; nur explizites last_write_wins ist erlaubt",
        "ru": "неизвестная политика {policy}; допускается только явная last_write_wins",
        "pt": "política desconhecida {policy}; apenas last_write_wins explícito é permitido",
        "zh-TW": "無法識別的策略 {policy}；只允許顯式宣告 last_write_wins",
    },
}
