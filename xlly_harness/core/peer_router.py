# -*- coding: utf-8 -*-
"""多设备任务转派与能力匹配（R136.78）。

定位
----
纯标准库、纯函数判定的**路由层**：输入「任务特征 + 本机能力 + 候选节点能力」，
输出三选一 ``local`` / ``delegate(peer)`` / ``ask_user``，并给出命中的规则与
理由。它不建连、不执行，也不改 ``handoff_security`` / ``handoff_transport`` /
``handoff_context`` 三个已定稿模块；真正的派发由调用方注入
（``delegate`` / ``local_run``），因此四端（含 Termux）都能离线单测。

判定顺序（先看能自足，再看要不要求人，最后才问人）
--------------------------------------------------
R1 任务特征不明（``unknown_requirements`` 或类别里含 ``unknown``）→ ``ask_user``；
R2 本机已具备全部所需能力 → ``local``（**绝不**把简单活推给远端）；
R3 能力信息冲突 / 时钟荒谬 → ``ask_user``（同 node 两套指纹、心跳在未来）；
R4 存在满足能力且在线、未满载、启用的节点 → ``delegate``（负载最低者）；
R5 没有可协同节点（离线 / 缺能力 / 满载 / 禁用 / 只有自己）→ 降级本机，
   用户可见提示必须出现「未协同成功」，禁止假装分布式跑过。

R3 排在 R2 之后是有意的：本机既然能独立完成，远端名册里的一点冲突就不值得
打断用户；只有真的要向远端求援时，信息可信度才成为前置条件。

阈值（全部可注入，便于单测与按端调参）
--------------------------------------
``DEFAULT_HEARTBEAT_TTL=60s``：心跳超过该值即视为**离线**（走降级，不 ask）；
``DEFAULT_LOAD_THRESHOLD=0.85``：负载达到该值的节点视为满载，不再派活；
``DEFAULT_CLOCK_SKEW=5s``：心跳时间超前超过该值视为时钟不可信 → ``ask_user``。

前向兼容
--------
能力描述带 ``schema_version``；``Capability.from_dict`` 对未知字段**不报错**，
原样收进 ``extra`` 并在 ``to_dict`` 回吐；未来版本里的已知字段照常解析，
不因版本号更大就拒绝工作（只如实记录版本，不猜新字段语义）。

零第三方依赖；不在模块级 import 包内业务模块（i18n / platforms 均为函数内
延迟导入，避免与 config 形成导入环，也便于本模块单独复制自测）。
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence, Tuple

__all__ = [
    "CAPABILITY_SCHEMA_VERSION",
    "DECISION_LOCAL", "DECISION_DELEGATE", "DECISION_ASK_USER",
    "RULE_TASK_UNCERTAIN", "RULE_LOCAL_CAPABLE", "RULE_DATA_CONFLICT",
    "RULE_DELEGATE", "RULE_DEGRADED",
    "DEFAULT_HEARTBEAT_TTL", "DEFAULT_LOAD_THRESHOLD", "DEFAULT_CLOCK_SKEW",
    "Capability", "TaskProfile", "Decision", "RouteOutcome", "PeerRejected",
    "missing_capabilities", "fingerprint", "is_online", "decide",
    "route_and_run", "platform_defaults", "probe_local_capability",
]

#: 能力描述 schema 版本。**加字段不升版**（前向兼容），改字段语义才升版。
CAPABILITY_SCHEMA_VERSION = 1

#: 三种判定结果（字符串常量，便于跨进程 / JSON 传输）。
DECISION_LOCAL = "local"
DECISION_DELEGATE = "delegate"
DECISION_ASK_USER = "ask_user"

#: 命中的规则号（理由字符串里同时给出编号与依据，便于日志对账）。
RULE_TASK_UNCERTAIN = "R1"
RULE_LOCAL_CAPABLE = "R2"
RULE_DATA_CONFLICT = "R3"
RULE_DELEGATE = "R4"
RULE_DEGRADED = "R5"

#: 心跳有效期：超过即视为离线（对齐 discovery 默认 60s）。
DEFAULT_HEARTBEAT_TTL = 60.0
#: 节点负载达到该值视为满载，不再派活（0.0~1.0）。
DEFAULT_LOAD_THRESHOLD = 0.85
#: 心跳时间允许超前的秒数；超过视为时钟不可信。
DEFAULT_CLOCK_SKEW = 5.0

#: 硬件能力令牌（与工具类别分开，便于理由文案点名缺哪一项）。
_HW_KEYS = ("desktop", "camera", "gpu", "resident")

#: ``Capability.to_dict`` 的已知字段；其余键原样进 ``extra``。
_KNOWN_FIELDS = frozenset((
    "schema_version", "node_id", "tool_categories", "has_desktop",
    "has_camera", "has_gpu", "can_resident", "load", "heartbeat_ts",
    "enabled", "platform",
))

#: 平台默认能力（纯数据，不做任何系统调用）。Linux 的桌面能力由探测函数按
#: ``DISPLAY`` / ``WAYLAND_DISPLAY`` 覆盖；Termux 明确无桌面。
_PLATFORM_DEFAULTS = {
    "win": {"desktop": True, "camera": False, "gpu": False, "resident": True},
    "linux": {"desktop": False, "camera": False, "gpu": False, "resident": True},
    "macos": {"desktop": True, "camera": False, "gpu": False, "resident": True},
    "termux": {"desktop": False, "camera": False, "gpu": False, "resident": True},
}

#: i18n 缺 key 时的最小回退（zh/en）。正式 key 见
#: ``2026-11-09/peer-router/outputs/I18N-KEYS.md``；i18n 合并后本表自然让位。
_FALLBACK = {
    "core.peer_router.reason.task_uncertain": {
        "zh": "任务特征不明确（{why}），不敢替用户决定由哪台设备执行",
        "en": "Task requirements are ambiguous ({why}); refusing to pick a device on the user's behalf",
    },
    "core.peer_router.reason.local_capable": {
        "zh": "本机已具备全部所需能力{detail}，不需要转派",
        "en": "This device already has every required capability{detail}; no delegation needed",
    },
    "core.peer_router.reason.data_conflict": {
        "zh": "能力信息不可信（{why}），不敢自作主张",
        "en": "Capability data is not trustworthy ({why}); refusing to decide unilaterally",
    },
    "core.peer_router.reason.delegate": {
        "zh": "本机缺少 {missing}；节点 {peer} 具备所需能力且在线（心跳 {age:.0f}s 前，负载 {load:.0%}，{rule}）",
        "en": "This device lacks {missing}; node {peer} has it and is online (heartbeat {age:.0f}s ago, load {load:.0%}, {rule})",
    },
    "core.peer_router.reason.degrade": {
        "zh": "没有可协同的在线节点（{why}）",
        "en": "No peer is available to collaborate ({why})",
    },
    "core.peer_router.notice.local": {
        "zh": "本机执行：{reason}",
        "en": "Running locally: {reason}",
    },
    "core.peer_router.notice.delegate": {
        "zh": "已转派给节点 {peer}：{reason}",
        "en": "Delegated to node {peer}: {reason}",
    },
    "core.peer_router.notice.degraded": {
        "zh": "本次未协同成功：{why}；已降级为本机单跑，任务继续执行。",
        "en": "Collaboration did not succeed this time: {why}; degraded to a local-only run, the task continues.",
    },
    "core.peer_router.notice.degraded_after_failure": {
        "zh": "本次未协同成功：{why}；已降级为本机单跑并重新执行，任务继续。",
        "en": "Collaboration did not succeed this time: {why}; degraded to a local-only run and re-executed, the task continues.",
    },
    "core.peer_router.notice.ask_user": {
        "zh": "无法确定执行设备：{reason}。请选择本机执行或指定节点。",
        "en": "Cannot determine which device should run this: {reason}. Choose local execution or a specific node.",
    },
    "core.peer_router.err.peer_rejected": {
        "zh": "节点 {peer} 拒收任务",
        "en": "Node {peer} rejected the task",
    },
    "core.peer_router.err.peer_unreachable": {
        "zh": "节点 {peer} 不可达：{err}",
        "en": "Node {peer} is unreachable: {err}",
    },
    "core.peer_router.err.delegate_missing": {
        "zh": "没有可用的转派通道",
        "en": "No delegation channel is available",
    },
    "core.peer_router.conflict.duplicate": {
        "zh": "节点 {node} 同时上报了两套不同的能力指纹",
        "en": "Node {node} reported two different capability fingerprints",
    },
    "core.peer_router.conflict.future_heartbeat": {
        "zh": "节点 {node} 的心跳时间超前 {ahead:.0f}s，时钟不可信",
        "en": "Node {node} heartbeat is {ahead:.0f}s in the future; its clock is not trustworthy",
    },
    "core.peer_router.why.no_peer": {
        "zh": "名册里没有其他节点",
        "en": "the roster contains no other node",
    },
    "core.peer_router.why.all_offline": {
        "zh": "所有候选节点离线或心跳过期",
        "en": "every candidate is offline or its heartbeat expired",
    },
    "core.peer_router.why.no_capable": {
        "zh": "在线节点均缺少所需能力（例如 {missing}）",
        "en": "online nodes all lack the required capability (e.g. {missing})",
    },
    "core.peer_router.why.disabled": {
        "zh": "具备能力的在线节点都被禁用",
        "en": "every capable online node is disabled",
    },
    "core.peer_router.why.overloaded": {
        "zh": "具备能力的在线节点负载均达到 {threshold:.0%}",
        "en": "every capable online node is at {threshold:.0%} load or above",
    },
    "core.peer_router.cap.desktop": {"zh": "桌面", "en": "desktop"},
    "core.peer_router.cap.camera": {"zh": "摄像头", "en": "camera"},
    "core.peer_router.cap.gpu": {"zh": "GPU", "en": "GPU"},
    "core.peer_router.cap.resident": {"zh": "常驻能力", "en": "resident capability"},
    "core.peer_router.cap.tool": {"zh": "工具类别 {name}", "en": "tool category {name}"},
    "core.peer_router.task.unknown_flag": {
        "zh": "调用方标记了 unknown_requirements",
        "en": "the caller flagged unknown_requirements",
    },
    "core.peer_router.task.unknown_category": {
        "zh": "所需工具类别里含 unknown",
        "en": "required tool categories contain 'unknown'",
    },
}


# ── 小工具 ────────────────────────────────────────────────────

def _msg(key: str, **kw) -> str:
    """取 i18n 文案；i18n 未合并该 key 时退回本模块的 zh/en 最小表。

    显式回退而不是直接返回 key：降级提示必须让用户看懂「这次没协同成功」，
    界面出现裸 key 等同于没有提示。正式 key 清单见 I18N-KEYS.md。
    """
    text = None
    try:
        from ..i18n import t          # 延迟导入：避免与 config 形成导入环
        got = t(key, **kw)
        if got and got != key:
            text = got
    except Exception:                  # noqa: BLE001 - i18n 故障不能拖垮路由
        text = None
    if text is None:
        item = _FALLBACK.get(key) or {}
        text = item.get("zh") or item.get("en") or key
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
        return out
    except (TypeError, ValueError):
        return float(default)


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return bool(default)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on", "y"):
        return True
    if text in ("0", "false", "no", "off", "n", ""):
        return False
    return bool(default)


def _clamp01(value: Any) -> float:
    return max(0.0, min(1.0, _as_float(value, 0.0)))


def _norm_categories(values: Iterable[Any]) -> frozenset:
    """工具类别统一小写去空白（大小写不敏感匹配）。非可迭代脏值按空集处理。"""
    if isinstance(values, str):
        values = [values]
    elif not hasattr(values, "__iter__"):
        values = ()
    out = set()
    for item in values or ():
        text = str(item or "").strip().lower()
        if text:
            out.add(text)
    return frozenset(out)


# ── 能力模型 ──────────────────────────────────────────────────

@dataclass(frozen=True)
class Capability:
    """一台设备的能力矩阵（不可变值对象）。

    必填只有 ``node_id``；其余字段都有保守默认（没有就是没有，不猜硬件）。
    ``extra`` 保存本版本不认识的字段，``to_dict`` 原样回吐以实现前向兼容。
    """

    node_id: str = ""
    tool_categories: frozenset = frozenset()
    has_desktop: bool = False
    has_camera: bool = False
    has_gpu: bool = False
    can_resident: bool = False
    load: float = 0.0
    heartbeat_ts: float = 0.0
    enabled: bool = True
    platform: str = ""
    schema_version: int = CAPABILITY_SCHEMA_VERSION
    extra: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "node_id", str(self.node_id or "").strip())
        object.__setattr__(self, "tool_categories", _norm_categories(self.tool_categories))
        object.__setattr__(self, "has_desktop", _as_bool(self.has_desktop))
        object.__setattr__(self, "has_camera", _as_bool(self.has_camera))
        object.__setattr__(self, "has_gpu", _as_bool(self.has_gpu))
        object.__setattr__(self, "can_resident", _as_bool(self.can_resident))
        object.__setattr__(self, "load", _clamp01(self.load))
        object.__setattr__(self, "heartbeat_ts", _as_float(self.heartbeat_ts, 0.0))
        object.__setattr__(self, "enabled", _as_bool(self.enabled, True))
        object.__setattr__(self, "platform", str(self.platform or "").strip().lower())
        object.__setattr__(
            self, "schema_version",
            _as_int(self.schema_version, CAPABILITY_SCHEMA_VERSION) or CAPABILITY_SCHEMA_VERSION)
        object.__setattr__(
            self, "extra",
            {str(k): v for k, v in dict(self.extra or {}).items()})

    # -- 序列化 -------------------------------------------------
    def to_dict(self) -> dict:
        """JSON 安全字典；未知字段原样带回（前向兼容）。"""
        out = {
            "schema_version": int(self.schema_version),
            "node_id": self.node_id,
            "tool_categories": sorted(self.tool_categories),
            "has_desktop": bool(self.has_desktop),
            "has_camera": bool(self.has_camera),
            "has_gpu": bool(self.has_gpu),
            "can_resident": bool(self.can_resident),
            "load": round(float(self.load), 4),
            "heartbeat_ts": float(self.heartbeat_ts),
            "enabled": bool(self.enabled),
            "platform": self.platform,
        }
        for key, value in (self.extra or {}).items():
            if key not in out:
                out[key] = value
        return out

    @classmethod
    def from_dict(cls, raw: Any, default_node_id: str = "") -> "Capability":
        """容忍式反序列化：类型不对就回默认值，未知字段进 ``extra``。

        版本号更大也照常读已知字段——前向兼容；不因不认识新字段就罢工。
        """
        data = raw if isinstance(raw, Mapping) else {}
        extra = {str(k): v for k, v in data.items() if str(k) not in _KNOWN_FIELDS}
        return cls(
            node_id=data.get("node_id") or default_node_id,
            tool_categories=data.get("tool_categories") or (),
            has_desktop=data.get("has_desktop"),
            has_camera=data.get("has_camera"),
            has_gpu=data.get("has_gpu"),
            can_resident=data.get("can_resident"),
            load=data.get("load"),
            heartbeat_ts=data.get("heartbeat_ts"),
            enabled=_as_bool(data.get("enabled"), True),
            platform=data.get("platform"),
            schema_version=_as_int(
                data.get("schema_version"), CAPABILITY_SCHEMA_VERSION),
            extra=extra,
        )


@dataclass(frozen=True)
class TaskProfile:
    """任务特征（调用方描述「这活需要什么」）。"""

    task_id: str = ""
    summary: str = ""
    required_categories: frozenset = frozenset()
    needs_desktop: bool = False
    needs_camera: bool = False
    needs_gpu: bool = False
    needs_resident: bool = False
    #: 调用方自己承认「说不清这活需要什么」——直接 ask_user，不猜。
    unknown_requirements: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "task_id", str(self.task_id or "").strip())
        object.__setattr__(self, "summary", str(self.summary or ""))
        object.__setattr__(self, "required_categories", _norm_categories(self.required_categories))
        object.__setattr__(self, "needs_desktop", _as_bool(self.needs_desktop))
        object.__setattr__(self, "needs_camera", _as_bool(self.needs_camera))
        object.__setattr__(self, "needs_gpu", _as_bool(self.needs_gpu))
        object.__setattr__(self, "needs_resident", _as_bool(self.needs_resident))
        object.__setattr__(self, "unknown_requirements", _as_bool(self.unknown_requirements))

    @classmethod
    def from_dict(cls, raw: Any, default_task_id: str = "") -> "TaskProfile":
        data = raw if isinstance(raw, Mapping) else {}
        return cls(
            task_id=data.get("task_id") or default_task_id,
            summary=data.get("summary") or "",
            required_categories=data.get("required_categories") or (),
            needs_desktop=data.get("needs_desktop"),
            needs_camera=data.get("needs_camera"),
            needs_gpu=data.get("needs_gpu"),
            needs_resident=data.get("needs_resident"),
            unknown_requirements=data.get("unknown_requirements"),
        )

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "summary": self.summary,
            "required_categories": sorted(self.required_categories),
            "needs_desktop": bool(self.needs_desktop),
            "needs_camera": bool(self.needs_camera),
            "needs_gpu": bool(self.needs_gpu),
            "needs_resident": bool(self.needs_resident),
            "unknown_requirements": bool(self.unknown_requirements),
        }


@dataclass(frozen=True)
class Decision:
    """一次纯判定结果。``reason`` 必须能解释「哪条规则、凭什么」。"""

    kind: str
    rule: str = ""
    peer: str = ""
    reason: str = ""
    notice: str = ""
    degraded: bool = False
    missing: Tuple[str, ...] = ()


@dataclass(frozen=True)
class RouteOutcome:
    """``route_and_run`` 的执行结果（含是否真的协同成功）。"""

    decision: Decision
    executed: bool = False
    where: str = ""
    result: Any = None
    degraded: bool = False
    notice: str = ""
    error: str = ""


class PeerRejected(RuntimeError):
    """对端**明确拒收**任务（不是网络错误）。调用方必须降级并告知用户。"""


# ── 能力匹配 ──────────────────────────────────────────────────

def missing_capabilities(task: TaskProfile, cap: Capability) -> Tuple[str, ...]:
    """返回该节点相对任务缺的能力令牌（空元组 = 完全胜任）。

    令牌固定顺序：``desktop`` / ``camera`` / ``gpu`` / ``resident`` /
    ``tool:<类别>``（类别按字母序），保证理由字符串可复现、可断言。
    """
    out = []
    if task.needs_desktop and not cap.has_desktop:
        out.append("desktop")
    if task.needs_camera and not cap.has_camera:
        out.append("camera")
    if task.needs_gpu and not cap.has_gpu:
        out.append("gpu")
    if task.needs_resident and not cap.can_resident:
        out.append("resident")
    for name in sorted(task.required_categories - cap.tool_categories):
        out.append("tool:" + name)
    return tuple(out)


def _missing_text(tokens: Sequence[str]) -> str:
    """把能力令牌翻成用户能看懂的中文/英文短语（i18n key 见 I18N-KEYS.md）。"""
    labels = []
    for token in tokens:
        if token in _HW_KEYS:
            labels.append(_msg("core.peer_router.cap." + token))
        elif token.startswith("tool:"):
            labels.append(_msg("core.peer_router.cap.tool", name=token[5:]))
        else:
            labels.append(token)
    return "、".join(labels) if labels else ""


def fingerprint(cap: Capability) -> str:
    """能力指纹：用于识别「同一节点两套说法」。

    故意排除 ``heartbeat_ts`` / ``load`` / ``enabled`` / ``schema_version``：
    前三个是易变运行态，版本号不同不代表能力不同（前向兼容只看已知字段）。
    """
    data = cap.to_dict()
    for key in ("heartbeat_ts", "load", "enabled", "schema_version"):
        data.pop(key, None)
    return json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)


def is_online(
    cap: Capability,
    now: Optional[float] = None,
    heartbeat_ttl: float = DEFAULT_HEARTBEAT_TTL,
    clock_skew: float = DEFAULT_CLOCK_SKEW,
) -> bool:
    """心跳是否新鲜到可以派活。

    规则：``heartbeat_ts > 0`` 且 ``now - heartbeat_ts`` 落在
    ``[-clock_skew, heartbeat_ttl]``。从未上报（0）一律视为离线。
    ``heartbeat_ts`` 在未来超过 ``clock_skew`` 时**不算在线**，由 ``decide``
    的 R3 单独判为信息冲突（避免把时钟荒谬当成正常在线）。
    """
    moment = time.time() if now is None else _as_float(now, 0.0)
    age = moment - _as_float(cap.heartbeat_ts, 0.0)
    return cap.heartbeat_ts > 0 and (-clock_skew) <= age <= float(heartbeat_ttl)


# ── 纯判定 ────────────────────────────────────────────────────

def _as_task(task: Any) -> TaskProfile:
    return task if isinstance(task, TaskProfile) else TaskProfile.from_dict(task)


def _as_cap(cap: Any, default_node_id: str = "") -> Capability:
    return cap if isinstance(cap, Capability) else Capability.from_dict(
        cap, default_node_id=default_node_id)


def _task_uncertain_reason(task: TaskProfile) -> str:
    why = []
    if task.unknown_requirements:
        why.append(_msg("core.peer_router.task.unknown_flag"))
    if "unknown" in task.required_categories:
        why.append(_msg("core.peer_router.task.unknown_category"))
    return "；".join(why)


def _find_conflict(
    peers: Sequence[Capability],
    local_id: str,
    now: float,
    clock_skew: float,
) -> str:
    """检出「同一节点两套能力指纹」与「心跳时间超前」两类不可信信息。"""
    seen = {}
    for cap in peers:
        if not cap.node_id or cap.node_id == local_id:
            continue                       # 名册混进自己不算能力冲突
        mark = fingerprint(cap)
        if cap.node_id in seen and seen[cap.node_id] != mark:
            return _msg("core.peer_router.conflict.duplicate", node=cap.node_id)
        seen[cap.node_id] = mark
    for cap in peers:
        if not cap.node_id:
            continue
        ahead = cap.heartbeat_ts - now
        if cap.heartbeat_ts > 0 and ahead > float(clock_skew):
            return _msg("core.peer_router.conflict.future_heartbeat",
                        node=cap.node_id, ahead=ahead)
    return ""


def _degrade_why(
    task: TaskProfile,
    peers: Sequence[Capability],
    local_id: str,
    now: float,
    heartbeat_ttl: float,
    load_threshold: float,
    clock_skew: float,
) -> str:
    """按「最贴近真相」的顺序给出降级原因（离线 → 缺能力 → 禁用 → 满载）。"""
    others = [p for p in peers if p.node_id and p.node_id != local_id]
    if not others:
        return _msg("core.peer_router.why.no_peer")
    online = [p for p in others
              if is_online(p, now, heartbeat_ttl, clock_skew)]
    if not online:
        return _msg("core.peer_router.why.all_offline")
    capable = [p for p in online if not missing_capabilities(task, p)]
    if not capable:
        example = missing_capabilities(task, online[0])
        return _msg("core.peer_router.why.no_capable",
                    missing=_missing_text(example) or "-")
    enabled_capable = [p for p in capable if p.enabled]
    if not enabled_capable:
        return _msg("core.peer_router.why.disabled")
    return _msg("core.peer_router.why.overloaded", threshold=load_threshold)


def decide(
    task: Any,
    local: Any,
    peers: Iterable[Any] = (),
    *,
    now: Optional[float] = None,
    heartbeat_ttl: float = DEFAULT_HEARTBEAT_TTL,
    load_threshold: float = DEFAULT_LOAD_THRESHOLD,
    clock_skew: float = DEFAULT_CLOCK_SKEW,
) -> Decision:
    """纯函数：任务特征 + 本机能力 + 候选节点能力 → local / delegate / ask_user。

    判定顺序见模块 docstring 的 R1–R5；``reason`` 永远写明命中的规则与依据，
    ``notice`` 永远是可以直接给用户看的整句（降级时必含「未协同成功」）。
    """
    prof = _as_task(task)
    home = _as_cap(local)
    moment = time.time() if now is None else _as_float(now, time.time())
    ttl = _as_float(heartbeat_ttl, DEFAULT_HEARTBEAT_TTL)
    threshold = _clamp01(load_threshold)
    skew = max(0.0, _as_float(clock_skew, DEFAULT_CLOCK_SKEW))
    cands = [_as_cap(p) for p in (peers or ())]

    # R1：任务本身说不清 -> 问用户，不猜。
    if prof.unknown_requirements or "unknown" in prof.required_categories:
        reason = _msg("core.peer_router.reason.task_uncertain",
                      why=_task_uncertain_reason(prof))
        return Decision(
            kind=DECISION_ASK_USER, rule=RULE_TASK_UNCERTAIN,
            reason=reason, notice=_msg("core.peer_router.notice.ask_user", reason=reason))

    # R2：本机能做就本机做——绝不把简单活推给远端。
    local_missing = missing_capabilities(prof, home)
    if not local_missing:
        detail = ""
        if prof.required_categories:
            detail = "（%s）" % "、".join(sorted(prof.required_categories))
        reason = _msg("core.peer_router.reason.local_capable", detail=detail)
        return Decision(
            kind=DECISION_LOCAL, rule=RULE_LOCAL_CAPABLE,
            reason=reason, notice=_msg("core.peer_router.notice.local", reason=reason))

    # R3：真要求援了，先确认信息可信；冲突/时钟荒谬 -> 问用户。
    conflict = _find_conflict(cands, home.node_id, moment, skew)
    if conflict:
        reason = _msg("core.peer_router.reason.data_conflict", why=conflict)
        return Decision(
            kind=DECISION_ASK_USER, rule=RULE_DATA_CONFLICT,
            reason=reason, notice=_msg("core.peer_router.notice.ask_user", reason=reason))

    # R4：挑一个在线、启用、能力齐全、未满载的节点，负载最低者优先。
    others = [p for p in cands if p.node_id and p.node_id != home.node_id]
    eligible = [
        p for p in others
        if p.enabled
        and is_online(p, moment, ttl, skew)
        and not missing_capabilities(prof, p)
        and p.load < threshold
    ]
    if eligible:
        best = min(eligible, key=lambda p: (round(p.load, 6), p.node_id))
        age = max(0.0, moment - best.heartbeat_ts)
        reason = _msg(
            "core.peer_router.reason.delegate",
            missing=_missing_text(local_missing),
            peer=best.node_id, age=age, load=best.load, rule=RULE_DELEGATE)
        return Decision(
            kind=DECISION_DELEGATE, rule=RULE_DELEGATE,
            peer=best.node_id, reason=reason, missing=local_missing,
            notice=_msg("core.peer_router.notice.delegate",
                        peer=best.node_id, reason=reason))

    # R5：没有任何可协同节点 -> 降级本机，并如实说「未协同成功」。
    why = _degrade_why(prof, cands, home.node_id, moment, ttl, threshold, skew)
    reason = _msg("core.peer_router.reason.degrade", why=why)
    return Decision(
        kind=DECISION_LOCAL, rule=RULE_DEGRADED,
        reason=reason, missing=local_missing, degraded=True,
        notice=_msg("core.peer_router.notice.degraded", why=why))


# ── 执行包装（把纯判定接到真实调用）───────────────────────────

def _degrade_after(
    prev: Decision,
    task: TaskProfile,
    why: str,
    local_run: Callable[[Any], Any],
    error: str = "",
) -> RouteOutcome:
    """转派失败后的统一降级：本机重跑 + 明确的「未协同成功」提示。"""
    notice = _msg("core.peer_router.notice.degraded_after_failure", why=why)
    degraded = replace(
        prev, kind=DECISION_LOCAL, rule=RULE_DEGRADED, peer="",
        reason=why, notice=notice, degraded=True)
    result = local_run(task)
    return RouteOutcome(
        decision=degraded, executed=True, where="local", result=result,
        degraded=True, notice=notice, error=error)


def route_and_run(
    task: Any,
    local: Any,
    peers: Iterable[Any] = (),
    *,
    delegate: Optional[Callable[[str, Any], Any]],
    local_run: Callable[[Any], Any],
    now: Optional[float] = None,
    heartbeat_ttl: float = DEFAULT_HEARTBEAT_TTL,
    load_threshold: float = DEFAULT_LOAD_THRESHOLD,
    clock_skew: float = DEFAULT_CLOCK_SKEW,
) -> RouteOutcome:
    """按判定结果执行：能转派就转派，转派失败**必须**降级本机并如实提示。

    关键纪律（对应「不许在无网络环境报成功」）：
      · 连接失败 / 超时 / 对方拒收 / 任何异常 → ``degraded=True``、
        ``where="local"``、``notice`` 含「未协同成功」，绝不返回假成功；
      · ``ask_user`` 不执行任何一侧，``executed=False``，把选择权交还用户；
      · 只有 ``delegate`` 正常返回才把 ``where`` 标成 ``peer:<id>``。
    """
    if not callable(local_run):
        raise TypeError("local_run 必须可调用")
    prof = _as_task(task)
    decision = decide(
        prof, local, peers, now=now, heartbeat_ttl=heartbeat_ttl,
        load_threshold=load_threshold, clock_skew=clock_skew)

    if decision.kind == DECISION_ASK_USER:
        return RouteOutcome(
            decision=decision, executed=False, where="", result=None,
            degraded=False, notice=decision.notice, error="")

    if decision.kind == DECISION_LOCAL:
        result = local_run(prof)
        return RouteOutcome(
            decision=decision, executed=True, where="local", result=result,
            degraded=decision.degraded, notice=decision.notice, error="")

    if not callable(delegate):
        return _degrade_after(
            decision, prof, _msg("core.peer_router.err.delegate_missing"),
            local_run, error="delegate_not_callable")

    try:
        result = delegate(decision.peer, prof)
    except PeerRejected as exc:
        why = _msg("core.peer_router.err.peer_rejected", peer=decision.peer)
        return _degrade_after(decision, prof, why, local_run,
                              error="%s: %s" % (type(exc).__name__, exc))
    except Exception as exc:                       # noqa: BLE001
        why = _msg("core.peer_router.err.peer_unreachable",
                   peer=decision.peer, err="%s: %s" % (type(exc).__name__, exc))
        return _degrade_after(decision, prof, why, local_run,
                              error="%s: %s" % (type(exc).__name__, exc))

    return RouteOutcome(
        decision=decision, executed=True, where="peer:" + decision.peer,
        result=result, degraded=False, notice=decision.notice, error="")


# ── 本机能力探测（平台差异只经 platforms 适配层）───────────────

def platform_defaults(platform_key: str) -> dict:
    """给定平台 key 的保守默认能力（纯数据，不碰系统）。

    Termux：明确无桌面 / 无摄像头 / 无 GPU，可常驻（wake lock 语义）；
    未识别平台：全部按「没有」处理，逼调用方显式声明，不猜。
    """
    key = str(platform_key or "").strip().lower()
    found = _PLATFORM_DEFAULTS.get(key)
    if found is None:
        return {"desktop": False, "camera": False, "gpu": False, "resident": False}
    return dict(found)


def _platform_key() -> str:
    """当前平台 key；适配层不可用时返回 ``unsupported``（不抛异常）。"""
    try:
        from ..platforms import current_platform_name
        return current_platform_name()
    except Exception:                              # noqa: BLE001
        return "unsupported"


def probe_local_capability(
    *,
    node_id: str = "",
    tool_categories: Iterable[Any] = (),
    load: float = 0.0,
    heartbeat_ts: Optional[float] = None,
    has_desktop: Optional[bool] = None,
    has_camera: Optional[bool] = None,
    has_gpu: Optional[bool] = None,
    can_resident: Optional[bool] = None,
    platform_key: str = "",
) -> Capability:
    """探测本机能力：平台默认值 + 调用方显式覆盖 + 实时负载/心跳。

    显式参数优先于平台默认值，便于用户声明「我这台 Linux 其实带桌面」。
    Linux 的桌面能力按 ``DISPLAY`` / ``WAYLAND_DISPLAY`` 判断；Termux 恒为
    无桌面（Android 上没有可用的本地桌面会话）。
    """
    key = str(platform_key or "").strip().lower() or _platform_key()
    base = platform_defaults(key)
    if key == "linux" and has_desktop is None:
        base["desktop"] = bool(os.environ.get("DISPLAY")
                               or os.environ.get("WAYLAND_DISPLAY"))
    return Capability(
        node_id=node_id,
        tool_categories=tool_categories,
        has_desktop=base["desktop"] if has_desktop is None else has_desktop,
        has_camera=base["camera"] if has_camera is None else has_camera,
        has_gpu=base["gpu"] if has_gpu is None else has_gpu,
        can_resident=base["resident"] if can_resident is None else can_resident,
        load=load,
        heartbeat_ts=time.time() if heartbeat_ts is None else heartbeat_ts,
        platform=key,
    )
