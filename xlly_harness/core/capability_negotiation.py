# -*- coding: utf-8 -*-
"""本机与对端的能力探测、声明与协商（2026-11-10）。

定位
----
一台设备在接活之前，必须先回答三件事：我能测出什么、测不出的算什么、缺了什么
就接不了。本模块只做这三件事：

  · **探测** ``probe_local_capability()``：CPU 核数 / 可用内存 / 磁盘余量 /
    网络可达性 / 终端宽度，纯标准库（``os`` / ``shutil`` / ``sys`` / ``socket``）；
  · **声明** ``LocalCapability.to_dict() / from_dict()``：能力可跨进程、跨设备
    传递；不认识的字段进 ``extra`` 原样回吐（前向兼容，对齐 ``peer_router`` 口径）；
  · **协商** ``negotiate(cap, req)``：三态 ``accept`` / ``reject`` /
    ``accept_degraded``，每一态都带 ``reason`` 与逐项明细。

本模块最重要的纪律：探不到就是 ``None``
----------------------------------------
``None`` != ``0`` != ``False`` != ``80``，三者语义相反：

  · Termux（Android）上可用内存、终端宽度、磁盘配额经常探不到。
    ``platforms.available_memory_bytes()`` 探不到返回 **0**，而 0 会被下游读成
    「内存耗尽」——这与「不知道」是完全不同的结论。所以本模块**故意不复用**它，
    宁可返回 None 让协商层走降级；
  · 终端宽度探不到时 ``shutil`` 默认塞 80，80 会让排版判定误以为「宽够」；
  · 网络可达性没给探测目标时返回 ``None``（未探测），不是 ``False``：
    「没测」与「测了不通」的处置不同。

因此探测函数**不抛异常、不填默认值**：失败一律 ``None``，原因写进
``LocalCapability.notes``（技术诊断串，不是用户可见文案）。

协商口径（不确定的能力不许当成具备）
------------------------------------
每个被要求的维度先归类为四态之一：

  ``met``           本地值已知且达标；
  ``insufficient``  本地值已知但不够 → ``reject``；
  ``unknown``       本地值探不到 → 看该项是否在 ``Requirement.strict_items``：
                    在 → ``reject``（硬性要求不许猜）；不在 → ``accept_degraded``
                    （可以接，但如实说明「按不确定受理」）；
  ``not_required``  需求没提这一项 → 不参与判定（探不到也不影响结论）。

``accept_degraded`` 的含义是「接了，但有一项是赌的」，不是「满足」；
``NegotiationResult.unknown`` 与 ``explain_unknown()`` 把这些项单独列给调用方，
供界面明示。三态优先级：``reject`` > ``accept_degraded`` > ``accept``。

边界
----
零第三方依赖；不做 ``os.name`` / ``sys.platform`` 分支（平台差异归 ``platforms/``）；
用户可见文本全部走 i18n key ``core.capability_negotiation.*``，本文件内的
``_FALLBACK`` 只是 i18n 尚未合并时的 zh/en 兜底（正式词条块见交付说明）。
"""
from __future__ import annotations

import os
import shutil
import socket
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional, Sequence, Tuple

__all__ = [
    "CAPABILITY_SCHEMA_VERSION",
    "VERDICT_ACCEPT", "VERDICT_REJECT", "VERDICT_ACCEPT_DEGRADED",
    "ITEM_CPU_CORES", "ITEM_MEM_AVAILABLE", "ITEM_DISK_FREE",
    "ITEM_NETWORK", "ITEM_TERM_WIDTH", "PROBE_ITEMS",
    "IMPACT_BLOCKING", "IMPACT_DEGRADE", "IMPACT_NONE",
    "STATE_MET", "STATE_INSUFFICIENT", "STATE_UNKNOWN", "STATE_NOT_REQUIRED",
    "DEFAULT_NETWORK_TIMEOUT", "DEFAULT_NETWORK_TARGET",
    "LocalCapability", "Requirement", "ItemVerdict", "NegotiationResult",
    "UnknownItem",
    "probe_cpu_cores", "probe_mem_available", "probe_disk_free",
    "probe_network", "probe_term_width", "probe_local_capability",
    "negotiate", "explain_unknown",
]

#: 能力描述 schema 版本。**加字段不升版**（前向兼容），改字段语义才 +1。
CAPABILITY_SCHEMA_VERSION = 1

#: 三种协商结论（字符串常量，便于跨进程 / JSON 传输与日志对账）。
VERDICT_ACCEPT = "accept"
VERDICT_REJECT = "reject"
VERDICT_ACCEPT_DEGRADED = "accept_degraded"

#: 五个探测项的名字（也是 i18n key 的后缀与 ``to_dict`` 的字段名）。
ITEM_CPU_CORES = "cpu_cores"
ITEM_MEM_AVAILABLE = "mem_available"
ITEM_DISK_FREE = "disk_free"
ITEM_NETWORK = "network"
ITEM_TERM_WIDTH = "term_width"

#: 固定顺序：未知项清单、理由拼接、测试断言都按这个顺序，保证可复现。
PROBE_ITEMS = (
    ITEM_CPU_CORES, ITEM_MEM_AVAILABLE, ITEM_DISK_FREE,
    ITEM_NETWORK, ITEM_TERM_WIDTH,
)

#: 单项判定状态。
STATE_MET = "met"
STATE_INSUFFICIENT = "insufficient"
STATE_UNKNOWN = "unknown"
STATE_NOT_REQUIRED = "not_required"

#: 未命中项对最终结论的影响。
IMPACT_BLOCKING = "blocking"     # 直接导致 reject
IMPACT_DEGRADE = "degrade"       # 导致 accept_degraded
IMPACT_NONE = "none"             # 不影响本次判定

#: 网络探测默认超时（秒）。只影响显式给了 target 的调用。
DEFAULT_NETWORK_TIMEOUT = 1.5

#: 网络探测的参考目标；**不会**被隐式使用，调用方要探测就得显式传。
DEFAULT_NETWORK_TARGET = ("1.1.1.1", 443)

#: Linux/Termux 的可用内存来源；Windows/macOS 没有这个文件 → None（不猜）。
_MEMINFO_PATH = "/proc/meminfo"

#: 字节类指标（展示时换算 MiB；0 是合法读数，None 才是「测不到」）。
_BYTES_ITEMS = (ITEM_MEM_AVAILABLE, ITEM_DISK_FREE)

#: ``LocalCapability.to_dict`` 的已知字段；其余键原样进 ``extra``。
_KNOWN_FIELDS = frozenset((
    "schema_version", "platform", "cpu_cores", "mem_available",
    "disk_free", "network", "term_width", "unknown",
))

#: ``Requirement.to_dict`` 的已知字段。
_REQ_FIELDS = frozenset((
    "task_id", "min_cpu_cores", "min_mem_available", "min_disk_free",
    "needs_network", "min_term_width", "strict_items",
))

#: 四条理由 key（单独提出来，避免 ``_msg`` 与 ``reason_key`` 两处写字面量写歪）。
_KEY_REASON_ACCEPT = "core.capability_negotiation.reason.accept"
_KEY_REASON_DEGRADED = "core.capability_negotiation.reason.accept_degraded"
_KEY_REASON_REJECT = "core.capability_negotiation.reason.reject"
_KEY_REASON_ANY = "core.capability_negotiation.reason.accept_any"

#: i18n 缺 key 时的最小回退（zh/en）。正式 10 语种词条块见交付说明；
#: i18n 合并后本表自然让位，调用路径不变。
_FALLBACK = {
    "core.capability_negotiation.item.cpu_cores": {
        "zh": "CPU 核数", "en": "CPU cores"},
    "core.capability_negotiation.item.mem_available": {
        "zh": "可用内存", "en": "available memory"},
    "core.capability_negotiation.item.disk_free": {
        "zh": "磁盘余量", "en": "free disk space"},
    "core.capability_negotiation.item.network": {
        "zh": "网络可达性", "en": "network reachability"},
    "core.capability_negotiation.item.term_width": {
        "zh": "终端宽度", "en": "terminal width"},
    "core.capability_negotiation.unit.cores": {
        "zh": "{n} 核", "en": "{n} cores"},
    "core.capability_negotiation.unit.columns": {
        "zh": "{n} 列", "en": "{n} columns"},
    "core.capability_negotiation.unit.mib": {
        "zh": "{n:.0f} MiB", "en": "{n:.0f} MiB"},
    "core.capability_negotiation.value.reachable": {
        "zh": "可达", "en": "reachable"},
    "core.capability_negotiation.value.unreachable": {
        "zh": "不可达", "en": "unreachable"},
    "core.capability_negotiation.cause.met": {
        "zh": "{item} 满足（{actual} ≥ {required}）",
        "en": "{item} is sufficient ({actual} ≥ {required})"},
    "core.capability_negotiation.cause.met_bool": {
        "zh": "{item} 满足（{actual}）",
        "en": "{item} is satisfied ({actual})"},
    "core.capability_negotiation.cause.insufficient": {
        "zh": "{item} 只有 {actual}，低于要求的 {required}",
        "en": "{item} is only {actual}, below the required {required}"},
    "core.capability_negotiation.cause.insufficient_bool": {
        "zh": "{item} 为「{actual}」，但这活要求「{required}」",
        "en": "{item} is {actual}, but this task requires {required}"},
    "core.capability_negotiation.cause.unknown_strict": {
        "zh": "{item} 探测不到，而这项是硬性要求，不能当作具备",
        "en": "{item} cannot be probed and is a hard requirement, so it cannot be counted as available"},
    "core.capability_negotiation.cause.unknown_soft": {
        "zh": "{item} 探测不到，只能按「不确定」受理，不视为具备",
        "en": "{item} cannot be probed; accepted as uncertain, not counted as available"},
    "core.capability_negotiation.reason.accept": {
        "zh": "能力满足：{detail}", "en": "Capability satisfied: {detail}"},
    "core.capability_negotiation.reason.accept_degraded": {
        "zh": "可以接，但需降级受理：{detail}",
        "en": "Can accept, but only in degraded mode: {detail}"},
    "core.capability_negotiation.reason.reject": {
        "zh": "不能接：{detail}", "en": "Cannot accept: {detail}"},
    "core.capability_negotiation.reason.accept_any": {
        "zh": "没有声明任何能力要求，按可接处理",
        "en": "No capability requirement was declared; treated as acceptable"},
    "core.capability_negotiation.impact.blocking": {
        "zh": "会直接导致拒绝", "en": "directly causes rejection"},
    "core.capability_negotiation.impact.degrade": {
        "zh": "会导致降级受理", "en": "causes degraded acceptance"},
    "core.capability_negotiation.impact.none": {
        "zh": "不影响本次判定", "en": "does not affect this decision"},
    "core.capability_negotiation.unknown.line": {
        "zh": "{item}：{impact}", "en": "{item}: {impact}"},
}


# ── 小工具 ────────────────────────────────────────────────────

def _msg(key: str, **kw) -> str:
    """取 i18n 文案；i18n 未合并该 key 时退回本模块的 zh/en 最小表。

    显式回退而不是返回裸 key：协商结论是给人看的，界面出现
    ``core.capability_negotiation.reason.reject`` 等于没有解释。
    """
    text = None
    try:
        from ..i18n import t          # 延迟导入：避免与 config 形成导入环
        got = t(key, **kw)
        if got and got != key:
            text = got
    except Exception:                  # noqa: BLE001 - i18n 故障不能拖垮协商
        text = None
    if text is None:
        item = _FALLBACK.get(key) or {}
        text = item.get("zh") or item.get("en") or key
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text


def _opt_pos_int(value: Any) -> Optional[int]:
    """正整数或 None：``None``/空串/脏值/<=0 一律 None（0 对核数无意义）。"""
    if value is None or value == "":
        return None
    try:
        out = int(value)
    except (TypeError, ValueError):
        return None
    return out if out > 0 else None


def _opt_bytes(value: Any) -> Optional[int]:
    """字节数或 None：``0`` 是合法读数（真的没余量），负数/脏值 → None。"""
    if value is None or value == "":
        return None
    try:
        out = int(value)
    except (TypeError, ValueError):
        return None
    return out if out >= 0 else None


def _opt_bool(value: Any) -> Optional[bool]:
    """三态布尔：认不出就是 None（不猜成 False）。"""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on", "y"):
        return True
    if text in ("0", "false", "no", "off", "n"):
        return False
    return None


def _as_map(value: Any) -> dict:
    """宽容取 dict：不是映射就当空（声明数据来自对端，不能因脏类型崩）。"""
    if isinstance(value, Mapping):
        return {str(k): v for k, v in value.items()}
    return {}


def _as_seq(value: Any) -> tuple:
    """宽容取序列：字符串按单元素，其余非序列当空。"""
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple, set, frozenset)):
        return tuple(value)
    return ()


def _fmt_value(item: str, value: Any) -> str:
    """把指标值翻成人能读的短串（单位也走 i18n key）。"""
    if value is None:
        return "-"
    if item in _BYTES_ITEMS:
        return _msg("core.capability_negotiation.unit.mib",
                    n=float(value) / (1024.0 * 1024.0))
    if item == ITEM_NETWORK:
        key = ("core.capability_negotiation.value.reachable" if value
               else "core.capability_negotiation.value.unreachable")
        return _msg(key)
    if item == ITEM_TERM_WIDTH:
        return _msg("core.capability_negotiation.unit.columns", n=int(value))
    if item == ITEM_CPU_CORES:
        return _msg("core.capability_negotiation.unit.cores", n=int(value))
    return str(value)


def _label(item: str) -> str:
    """探测项的界面名称。"""
    return _msg("core.capability_negotiation.item." + item)


def _impact_text(impact: str) -> str:
    """影响等级的人话。"""
    return _msg("core.capability_negotiation.impact." + impact)


def _platform_key() -> str:
    """当前平台 key；适配层不可用时返回 ``unsupported``（不抛异常）。"""
    try:
        from ..platforms import current_platform_name
        return str(current_platform_name() or "") or "unsupported"
    except Exception:                  # noqa: BLE001
        return "unsupported"


# ── 探测（探不到一律 None，不抛错、不填默认值）─────────────────

def probe_cpu_cores() -> Optional[int]:
    """CPU 核数；``os.cpu_count()`` 返回 None/0 时如实给 None。"""
    try:
        raw = os.cpu_count()
    except Exception:                  # noqa: BLE001
        return None
    return _opt_pos_int(raw)


def probe_mem_available(meminfo_path: str = _MEMINFO_PATH) -> Optional[int]:
    """可用内存（字节），取自 ``/proc/meminfo`` 的 ``MemAvailable``。

    Windows / macOS 没有这个文件 → None，**不拿 MemFree 或 0 顶替**：
    MemFree 是「完全空闲」而非「可回收后可用」，拿它当可用内存会系统性低估。
    老内核没有 MemAvailable 字段 → 同样 None。
    """
    try:
        with open(meminfo_path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.startswith("MemAvailable:"):
                    continue
                parts = line.split()
                if len(parts) < 2:
                    return None
                kb = int(parts[1])
                return kb * 1024 if kb > 0 else None
    except (OSError, ValueError, UnicodeError):
        return None
    return None


def probe_disk_free(path: Optional[str] = None) -> Optional[int]:
    """磁盘余量（字节）；路径不存在/无权限 → None，真的 0 保留 0。"""
    target = path or os.getcwd()
    try:
        usage = shutil.disk_usage(target)
    except (OSError, ValueError):
        return None
    return _opt_bytes(getattr(usage, "free", None))


def probe_network(
    target: Optional[Sequence[Any]] = None,
    *,
    timeout: float = DEFAULT_NETWORK_TIMEOUT,
    connector: Optional[Callable[..., Any]] = None,
) -> Optional[bool]:
    """TCP 可达性：``True`` 握手成功 / ``False`` 明确不可达 / ``None`` 未探测或不可判。

    ``target`` 为 None（默认）→ None：本模块**不会**自己找目标去连，
    避免库被 import 后偷偷发流量。要探测就显式传 ``DEFAULT_NETWORK_TARGET``
    或项目自己的服务地址。

    ``connector(host, port, timeout)`` 可注入，便于离线单测；
    注入方返回 None 表示「测不了」，原样透传为 None。
    """
    if target is None:
        return None
    if not isinstance(target, (tuple, list)) or len(target) != 2:
        return None
    try:
        host_text = str(target[0] or "").strip()
        port_num = int(target[1])
    except (TypeError, ValueError):
        return None
    if not host_text or not 0 < port_num < 65536:
        return None
    try:
        if connector is not None:
            got = connector(host_text, port_num, timeout)
            return None if got is None else bool(got)
        with socket.create_connection((host_text, port_num), timeout=timeout):
            return True
    except OSError:
        return False                   # 拒绝 / 超时 / 无路由：明确不可达
    except Exception:                  # noqa: BLE001 - 不可判的异常归「不知道」
        return None


def probe_term_width(stream: Any = None) -> Optional[int]:
    """终端宽度（列）；非 TTY 一律 None，**不拿 80 冒充**。

    管道、重定向、CI、被采集的 stdout 都不是 TTY，此时真实宽度无人知晓；
    ``shutil`` 的 80 是「常见默认」不是「测量值」。
    """
    out = sys.stdout if stream is None else stream
    try:
        if not out.isatty():
            return None
    except (AttributeError, ValueError):
        return None
    if stream is None:
        try:
            size = shutil.get_terminal_size(fallback=(-1, -1))
        except (OSError, ValueError, AttributeError):
            return None
        return _opt_pos_int(getattr(size, "columns", None))
    # 显式传了流：按这个流自己的真实句柄量，避免 sys.__stdout__ 串台。
    try:
        return _opt_pos_int(os.get_terminal_size(out.fileno()).columns)
    except (AttributeError, ValueError, OSError):
        return None


def probe_local_capability(
    *,
    disk_path: Optional[str] = None,
    network_target: Optional[Sequence[Any]] = None,
    network_timeout: float = DEFAULT_NETWORK_TIMEOUT,
    connector: Optional[Callable[..., Any]] = None,
    stream: Any = None,
    platform_key: str = "",
    probes: Optional[Mapping[str, Callable[[], Any]]] = None,
) -> LocalCapability:
    """跑一遍五个探测项，组装成 ``LocalCapability``。

    ``probes`` 可按项覆盖探测函数（键为 ``PROBE_ITEMS`` 之一），便于离线单测与
    「模拟 Termux 探不到」；被覆盖的函数**抛异常也只会变成 None + note**，
    绝不让协商的前置探测把调用方打崩。
    """
    hooks = {
        ITEM_CPU_CORES: probe_cpu_cores,
        ITEM_MEM_AVAILABLE: probe_mem_available,
        ITEM_DISK_FREE: lambda: probe_disk_free(disk_path),
        ITEM_NETWORK: lambda: probe_network(
            network_target, timeout=network_timeout, connector=connector),
        ITEM_TERM_WIDTH: lambda: probe_term_width(stream),
    }
    for name, fn in (probes or {}).items():
        if name in PROBE_ITEMS and callable(fn):
            hooks[name] = fn

    values = {}
    notes = {}
    for item in PROBE_ITEMS:
        try:
            values[item] = hooks[item]()
        except Exception as exc:       # noqa: BLE001 - 探测失败只降级为「不知道」
            values[item] = None
            notes[item] = "probe raised %s: %s" % (type(exc).__name__, exc)
        else:
            if values[item] is None:
                notes.setdefault(item, "not_detectable")

    return LocalCapability(
        cpu_cores=values[ITEM_CPU_CORES],
        mem_available=values[ITEM_MEM_AVAILABLE],
        disk_free=values[ITEM_DISK_FREE],
        network=values[ITEM_NETWORK],
        term_width=values[ITEM_TERM_WIDTH],
        platform=str(platform_key or "").strip().lower() or _platform_key(),
        notes=notes,
    )


# ── 声明模型 ──────────────────────────────────────────────────

@dataclass(frozen=True)
class LocalCapability:
    """一台设备的能力声明（不可变值对象）。

    五个指标都是 ``Optional``：``None`` = 测不到，不是 0/False/80。
    ``notes`` 只放技术诊断（如 ``"not_detectable"``），**不上界面**、不进
    ``to_dict``：诊断串含路径与异常名，属于本机调试信息。
    """

    cpu_cores: Optional[int] = None
    mem_available: Optional[int] = None
    disk_free: Optional[int] = None
    network: Optional[bool] = None
    term_width: Optional[int] = None
    platform: str = ""
    schema_version: int = CAPABILITY_SCHEMA_VERSION
    notes: Mapping[str, str] = field(default_factory=dict)
    extra: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # 脏值统一收敛成 None：声明来自对端，不能因一个坏字段就崩。
        object.__setattr__(self, "cpu_cores", _opt_pos_int(self.cpu_cores))
        object.__setattr__(self, "mem_available", _opt_bytes(self.mem_available))
        object.__setattr__(self, "disk_free", _opt_bytes(self.disk_free))
        object.__setattr__(self, "network", _opt_bool(self.network))
        object.__setattr__(self, "term_width", _opt_pos_int(self.term_width))
        object.__setattr__(self, "platform", str(self.platform or "").strip().lower())
        object.__setattr__(
            self, "schema_version",
            _opt_pos_int(self.schema_version) or CAPABILITY_SCHEMA_VERSION)
        object.__setattr__(self, "notes", _as_map(self.notes))
        object.__setattr__(self, "extra", _as_map(self.extra))

    def value(self, item: str) -> Any:
        """按探测项名取值；未知项名是编程错误，显式报错。"""
        if item not in PROBE_ITEMS:
            raise KeyError("未知探测项：%r（可选：%s）"
                           % (item, ", ".join(PROBE_ITEMS)))
        return getattr(self, item)

    def unknown_items(self) -> Tuple[str, ...]:
        """探测不到的项（按 ``PROBE_ITEMS`` 固定顺序）。"""
        return tuple(item for item in PROBE_ITEMS if self.value(item) is None)

    def known_items(self) -> Tuple[str, ...]:
        """探测到的项；注意值为 0 / False 也算「测到了」。"""
        return tuple(item for item in PROBE_ITEMS if self.value(item) is not None)

    def to_dict(self) -> dict:
        """JSON 安全字典；``unknown`` 让对端一眼看出哪些项是不知道。"""
        out = {
            "schema_version": int(self.schema_version),
            "platform": self.platform,
            "cpu_cores": self.cpu_cores,
            "mem_available": self.mem_available,
            "disk_free": self.disk_free,
            "network": self.network,
            "term_width": self.term_width,
            "unknown": list(self.unknown_items()),
        }
        for key, val in self.extra.items():
            out.setdefault(key, val)
        return out

    @classmethod
    def from_dict(cls, raw: Any) -> "LocalCapability":
        """容忍式反序列化：类型不对取 None，未知字段进 ``extra``（不丢数据）。

        注意区分「缺字段」与「写了 0」：缺 ``disk_free`` → None（没声明）；
        写了 ``disk_free: 0`` → 0（声明了「没余量」）。
        """
        data = raw if isinstance(raw, Mapping) else {}
        extra = {str(k): v for k, v in data.items() if str(k) not in _KNOWN_FIELDS}
        return cls(
            cpu_cores=data.get("cpu_cores"),
            mem_available=data.get("mem_available"),
            disk_free=data.get("disk_free"),
            network=data.get("network"),
            term_width=data.get("term_width"),
            platform=data.get("platform"),
            schema_version=data.get("schema_version"),
            extra=extra,
        )


@dataclass(frozen=True)
class Requirement:
    """一次任务的能力要求（调用方声明「这活至少需要什么」）。

    ``None`` 表示**不判定这一项**；``needs_network=False`` 也表示不判定
    （「不需要网络」不是「必须没有网络」）。
    ``strict_items``：探不到就必须拒绝的项；不在其中的项探不到时降级受理。
    """

    task_id: str = ""
    min_cpu_cores: Optional[int] = None
    min_mem_available: Optional[int] = None
    min_disk_free: Optional[int] = None
    needs_network: Optional[bool] = None
    min_term_width: Optional[int] = None
    strict_items: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "task_id", str(self.task_id or "").strip())
        object.__setattr__(self, "min_cpu_cores", _opt_pos_int(self.min_cpu_cores))
        object.__setattr__(self, "min_mem_available", _opt_bytes(self.min_mem_available))
        object.__setattr__(self, "min_disk_free", _opt_bytes(self.min_disk_free))
        object.__setattr__(self, "min_term_width", _opt_pos_int(self.min_term_width))
        object.__setattr__(self, "needs_network", _opt_bool(self.needs_network))
        wanted = {str(x).strip() for x in _as_seq(self.strict_items)}
        # 固定按 PROBE_ITEMS 顺序，理由串与断言才可复现。
        object.__setattr__(
            self, "strict_items",
            tuple(item for item in PROBE_ITEMS if item in wanted))

    def threshold_for(self, item: str) -> Any:
        """该项的门槛；None = 不判定（需求没提 / 或者「不需要网络」）。"""
        if item == ITEM_CPU_CORES:
            return self.min_cpu_cores
        if item == ITEM_MEM_AVAILABLE:
            return self.min_mem_available
        if item == ITEM_DISK_FREE:
            return self.min_disk_free
        if item == ITEM_NETWORK:
            return True if self.needs_network else None
        if item == ITEM_TERM_WIDTH:
            return self.min_term_width
        return None

    def is_strict(self, item: str) -> bool:
        """该项探不到时是否必须拒绝。"""
        return item in self.strict_items

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "min_cpu_cores": self.min_cpu_cores,
            "min_mem_available": self.min_mem_available,
            "min_disk_free": self.min_disk_free,
            "needs_network": self.needs_network,
            "min_term_width": self.min_term_width,
            "strict_items": list(self.strict_items),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "Requirement":
        """容忍式反序列化：坏类型收敛成「不判定」，不抛错。"""
        data = raw if isinstance(raw, Mapping) else {}
        return cls(
            task_id=data.get("task_id"),
            min_cpu_cores=data.get("min_cpu_cores"),
            min_mem_available=data.get("min_mem_available"),
            min_disk_free=data.get("min_disk_free"),
            needs_network=data.get("needs_network"),
            min_term_width=data.get("min_term_width"),
            strict_items=_as_seq(data.get("strict_items")),
        )


@dataclass(frozen=True)
class ItemVerdict:
    """单个探测项的判定结果。``actual`` 为 None 即「探不到」。"""

    item: str
    state: str
    actual: Any = None
    required: Any = None
    impact: str = IMPACT_NONE

    def met(self) -> bool:
        return self.state == STATE_MET

    def to_dict(self) -> dict:
        return {
            "item": self.item,
            "state": self.state,
            "actual": self.actual,
            "required": self.required,
            "impact": self.impact,
        }


@dataclass(frozen=True)
class UnknownItem:
    """「探测不到的项 + 它对结论的影响」的展示项（需求 4 的落点）。"""

    item: str
    impact: str
    text: str


@dataclass(frozen=True)
class NegotiationResult:
    """一次协商的完整结论：结论 + 理由 + 逐项明细 + 三类清单。"""

    verdict: str
    reason: str = ""
    reason_key: str = ""
    items: Tuple[ItemVerdict, ...] = ()
    unknown: Tuple[str, ...] = ()
    blocking: Tuple[str, ...] = ()
    degraded_by: Tuple[str, ...] = ()

    def accepted(self) -> bool:
        """接不接（``accept_degraded`` 也算接，调用方需另看 ``degraded_by``）。"""
        return self.verdict in (VERDICT_ACCEPT, VERDICT_ACCEPT_DEGRADED)

    def degraded(self) -> bool:
        return self.verdict == VERDICT_ACCEPT_DEGRADED

    def item(self, name: str) -> Any:
        """按项名取 ``ItemVerdict``；没有该项返回 None。"""
        for one in self.items:
            if one.item == name:
                return one
        return None

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict,
            "reason": self.reason,
            "reason_key": self.reason_key,
            "items": [one.to_dict() for one in self.items],
            "unknown": list(self.unknown),
            "blocking": list(self.blocking),
            "degraded_by": list(self.degraded_by),
        }


# ── 协商 ──────────────────────────────────────────────────────

def _as_cap(value: Any) -> LocalCapability:
    return value if isinstance(value, LocalCapability) else LocalCapability.from_dict(value)


def _as_req(value: Any) -> Requirement:
    if isinstance(value, Requirement):
        return value
    return Requirement.from_dict(value)


def _judge(item: str, cap: LocalCapability, req: Requirement) -> ItemVerdict:
    """单一项判定：不判定 / 已知达标 / 已知不够 / 探不到（分硬性、软性）。"""
    required = req.threshold_for(item)
    actual = cap.value(item)
    if required is None:
        return ItemVerdict(item, STATE_NOT_REQUIRED, actual, None, IMPACT_NONE)
    if actual is None:
        impact = IMPACT_BLOCKING if req.is_strict(item) else IMPACT_DEGRADE
        return ItemVerdict(item, STATE_UNKNOWN, None, required, impact)
    # 数字比较大小，网络用 True/False 比较，两者都可用 >= 表达「够不够」。
    ok = actual >= required
    return ItemVerdict(
        item, STATE_MET if ok else STATE_INSUFFICIENT,
        actual, required, IMPACT_NONE if ok else IMPACT_BLOCKING)


def _cause_text(verdict: ItemVerdict) -> str:
    """把单项判定翻成理由里的一段话（同项只出现一次）。"""
    name = _label(verdict.item)
    if verdict.state == STATE_MET:
        if verdict.item == ITEM_NETWORK:
            return _msg("core.capability_negotiation.cause.met_bool",
                        item=name, actual=_fmt_value(verdict.item, verdict.actual))
        return _msg("core.capability_negotiation.cause.met", item=name,
                    actual=_fmt_value(verdict.item, verdict.actual),
                    required=_fmt_value(verdict.item, verdict.required))
    if verdict.state == STATE_INSUFFICIENT:
        if verdict.item == ITEM_NETWORK:
            return _msg("core.capability_negotiation.cause.insufficient_bool",
                        item=name, actual=_fmt_value(verdict.item, verdict.actual),
                        required=_fmt_value(verdict.item, verdict.required))
        return _msg("core.capability_negotiation.cause.insufficient", item=name,
                    actual=_fmt_value(verdict.item, verdict.actual),
                    required=_fmt_value(verdict.item, verdict.required))
    if verdict.state == STATE_UNKNOWN:
        key = ("core.capability_negotiation.cause.unknown_strict"
               if verdict.impact == IMPACT_BLOCKING
               else "core.capability_negotiation.cause.unknown_soft")
        return _msg(key, item=name)
    return ""


def negotiate(capability: Any, requirement: Any = None) -> NegotiationResult:
    """本机能否接这个任务 → ``accept`` / ``reject`` / ``accept_degraded``。

    判定不是「逐项打分」，而是「一票否决 + 一票降级」：
      · 任一被要求项已知不够，或探不到且属于 ``strict_items`` → ``reject``；
      · 否则只要能接但有探不到的非硬性项 → ``accept_degraded``；
      · 全部达标 → ``accept``；``requirement`` 为空（啥也没要求）→ ``accept``。

    ``reason`` 永远列明每个参与判定的项（达标项也列，便于对账），
    ``unknown`` 永远列出全部探不到的项，即使它不影响结论。
    """
    cap = _as_cap(capability)
    req = _as_req(requirement)
    verdicts = tuple(_judge(item, cap, req) for item in PROBE_ITEMS)
    active = [one for one in verdicts if one.state != STATE_NOT_REQUIRED]
    blocking = tuple(one.item for one in verdicts if one.impact == IMPACT_BLOCKING)
    degraded_by = tuple(one.item for one in verdicts if one.impact == IMPACT_DEGRADE)
    detail = "；".join(text for text in (_cause_text(one) for one in active) if text)

    if blocking:
        return NegotiationResult(
            verdict=VERDICT_REJECT,
            reason=_msg(_KEY_REASON_REJECT, detail=detail),
            reason_key=_KEY_REASON_REJECT, items=verdicts,
            unknown=cap.unknown_items(), blocking=blocking, degraded_by=degraded_by)
    if degraded_by:
        return NegotiationResult(
            verdict=VERDICT_ACCEPT_DEGRADED,
            reason=_msg(_KEY_REASON_DEGRADED, detail=detail),
            reason_key=_KEY_REASON_DEGRADED, items=verdicts,
            unknown=cap.unknown_items(), blocking=(), degraded_by=degraded_by)
    if not active:
        return NegotiationResult(
            verdict=VERDICT_ACCEPT, reason=_msg(_KEY_REASON_ANY),
            reason_key=_KEY_REASON_ANY, items=verdicts,
            unknown=cap.unknown_items(), blocking=(), degraded_by=())
    return NegotiationResult(
        verdict=VERDICT_ACCEPT, reason=_msg(_KEY_REASON_ACCEPT, detail=detail),
        reason_key=_KEY_REASON_ACCEPT, items=verdicts,
        unknown=cap.unknown_items(), blocking=(), degraded_by=())


def explain_unknown(capability: Any, requirement: Any = None) -> Tuple[UnknownItem, ...]:
    """把「探测不到的项」单独列出来，并说明它对结论的影响。

    这是需求 4 的落点：调用方（界面 / 日志）不必自己推断「探不到算不算事」，
    本函数按需求给出的影响等级直接可用：
      ``blocking`` → 会拒绝；``degrade`` → 会降级受理；``none`` → 不影响。
    不传 ``requirement`` 时全部为 ``none``（没有要求，自然无从影响）。
    """
    cap = _as_cap(capability)
    req = _as_req(requirement)
    out = []
    for item in cap.unknown_items():
        impact = _judge(item, cap, req).impact
        out.append(UnknownItem(
            item=item, impact=impact,
            text=_msg("core.capability_negotiation.unknown.line",
                      item=_label(item), impact=_impact_text(impact))))
    return tuple(out)


# TODO(接入): 由派发/监控侧在转派前调用
#   negotiate(probe_local_capability(...), requirement)；
#   本模块不新增运行入口、不调用 run_agent、不自行发网络流量。
