# -*- coding: utf-8 -*-
"""跨设备任务交接的**计划层**：搬什么、搬到哪、哪些搬不过去、失败退回哪。

定位
----
``core/handoff_context`` 管「交接哪些内容」，``core/handoff_transport`` 管「包怎么过去」，
``core/handoff_security`` 管「是不是对的人发的」，``core/handoff_protocol`` 管握手与幂等。
四者都假设计划已经存在。本模块补的是**决策**：给定源设备能力、目标设备能力与任务需求，
先算出一份可逐字节复算的交接计划，再交给上面四层去执行。

用户场景
--------
晚上笔记本跑长任务，人要去上课，机器要关机；任务交到云服务器接着跑，手机上收结果。
用户真正需要知道的是三件事：**哪些东西会过去、哪些过不去、过去了能不能退回来**。

三态结论（不允许布尔 ``ok``）
---------------------------
``HANDOFF_FULL``     本次**没有丢弃任何条目**。注意它只承诺「条目不丢」：
                     既不承诺「有内容」（空任务同样是 full，用 ``is_empty`` 区分），
                     也不承诺「形态未降级」（fallback 会置换表现形式，读 ``fallback_used``）；
``HANDOFF_PARTIAL``  有不可迁移项，但主体仍可执行——**结论成立的前提是 ``dropped`` 非空**；
``HANDOFF_BLOCKED``  **不要拿这个包去执行**。含义是「这次交接本身不成立」，不是「包有点小」：
                     关键项缺失、或关键项自己就放不下预算，下游若拿缺关键项的包继续跑，
                     会在错误假设上继续执行。``dropped`` 在 blocked 时同样非空，且至少包含
                     被挡住的关键项标识，调用方可以直接定位是哪一项撑爆了预算。

一个状态词只承诺一件事
----------------------
``conclusion`` 仅回答「整单能不能执行」；「有没有内容」「形态有没有降级」用两个独立字段承担：
``is_empty``（本次交接条目数为 0，与 ``full`` 独立）、``fallback_used``（是否有步骤走了替代方案）。
同一字段扛两个含义，下游必然误读。

为什么必须显式 ``dropped``
-------------------------
静默丢弃是最坏的结果：用户以为交接成功，回来发现上下文少了一段，而计划里没有任何痕迹。
因此每个不可迁移项都带四元组 ``item`` / ``reason_code`` / ``detail_key`` / ``detail``，
``detail`` 是已经渲染好的一句人话（默认中文），``detail_key`` 供界面按语言重渲染。
``PARTIAL`` 在实现上只可能由非空 ``dropped`` 触发，断言语义见测试。

步骤与回滚
----------
计划是**有序步骤**：``step_id`` 从 1 起，首步 ``rollback_to is None``，第 n 步的
``rollback_to`` 恒为 n-1（即上一步的 ID）。步骤顺序由 ``(-priority, item, kind, action)``
排序得到，与输入列表顺序无关——所以同一份能力/需求，无论调用方怎么排列 items，
输出都逐字节一致。

预算门
------
体积与耗时都给「估计值 + 上界」：上界按请求里的 ``estimates`` 有理数倍数向上取整
（默认体积 6/5、耗时 3/2），保证 ``upper >= estimate``。总量上界超出目标预算时，
按优先级**从低到高**逐项舍弃并记入 ``dropped``（不是静默裁掉），结论降为 ``PARTIAL``；
若关键项自己就超预算、舍次要项也救不回来，则整单 ``BLOCKED`` 并写明
``blocked_code``。若全部项都被舍弃，按 ``BLOCKED``（``nothing_transferable``）处理。

能力依赖
--------
目标设备缺某项能力时只有两条合法出路：该步给出 ``fallback``（步骤保留，``degraded``
为真、``capabilities.resolved_by == "fallback"``），或整步进 ``dropped``。
计划中不会存在「目标做不到、又没有替代方案」的步骤，测试按该不变量逐条校验。
凭据类（``credentials``）默认动作是 ``reissue_credentials`` 而不是复制，避免把密钥搬过设备。

纯函数边界
----------
不接受时间参数、不读文件系统、不写盘、不发网络、不做平台分支；只用标准库 ``json``
做规范化输出。``localize`` 只查本模块的 ``I18N_ENTRIES`` 常量，不 import i18n 运行时，
因此计划阶段不会触碰任何磁盘状态。i18n 词条集中在模块尾部，占位符跨语种一致；
本批**不修改**任何 i18n 文件，解冻后原样并入即可。

本批仅在 Windows 实跑；Linux / macOS / Termux 未运行验证（代码层面无平台分支）。
"""
from __future__ import annotations

import json

__all__ = [
    "SCHEMA", "VERSION", "LANGUAGES",
    "HANDOFF_FULL", "HANDOFF_PARTIAL", "HANDOFF_BLOCKED", "CONCLUSIONS",
    "REASON_CAPABILITY_MISSING", "REASON_SOURCE_CAPABILITY_MISSING",
    "REASON_UNSUPPORTED_KIND", "REASON_BUDGET_SIZE", "REASON_BUDGET_TIME",
    "REASON_NO_ACTION", "REASON_NOTHING_TRANSFERABLE", "REASON_CODES",
    "KINDS", "ACTION_BY_KIND", "BUDGET_REASONS",
    "DEFAULT_SIZE_UPPER_NUM", "DEFAULT_SIZE_UPPER_DEN",
    "DEFAULT_DURATION_UPPER_NUM", "DEFAULT_DURATION_UPPER_DEN",
    "localize", "plan_handoff", "plan_json", "I18N_ENTRIES",
]

#: 计划自身的 schema（与 context bundle / envelope 是两个维度）。
SCHEMA = "xlly.handoff.plan"
VERSION = 1

#: 词条语种全集；新增语种只改这里与下方词条表。
LANGUAGES = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

#: 三态结论。故意不用布尔 ``ok``：部分成功与彻底失败是两种完全不同的处置。
HANDOFF_FULL = "full"
HANDOFF_PARTIAL = "partial"
HANDOFF_BLOCKED = "blocked"
CONCLUSIONS = (HANDOFF_FULL, HANDOFF_PARTIAL, HANDOFF_BLOCKED)

#: 不可迁移原因码（稳定机器码，不是给用户看的句子）。
REASON_CAPABILITY_MISSING = "capability_missing"
REASON_SOURCE_CAPABILITY_MISSING = "source_capability_missing"
REASON_UNSUPPORTED_KIND = "unsupported_kind"
REASON_BUDGET_SIZE = "budget_size_exceeded"
REASON_BUDGET_TIME = "budget_time_exceeded"
REASON_NO_ACTION = "no_action"
REASON_NOTHING_TRANSFERABLE = "nothing_transferable"
REASON_CODES = (
    REASON_CAPABILITY_MISSING,
    REASON_SOURCE_CAPABILITY_MISSING,
    REASON_UNSUPPORTED_KIND,
    REASON_BUDGET_SIZE,
    REASON_BUDGET_TIME,
    REASON_NO_ACTION,
    REASON_NOTHING_TRANSFERABLE,
)
#: 由预算门触发的原因码集合（用于 ``blocked_code`` 归因）。
BUDGET_REASONS = (REASON_BUDGET_SIZE, REASON_BUDGET_TIME)

#: 允许的迁移类型；不在表内一律 ``unsupported_kind``，不猜。
KINDS = ("session", "context", "workspace", "artifact", "cache", "process",
         "credentials")

#: 类型 → 默认动作。``credentials`` 用重签发而非复制，避免密钥跨设备。
ACTION_BY_KIND = {
    "session": "transfer_session_snapshot",
    "context": "transfer_context_bundle",
    "workspace": "sync_workspace_files",
    "artifact": "copy_artifacts",
    "cache": "rebuild_cache",
    "process": "resume_process",
    "credentials": "reissue_credentials",
}

#: 上界倍数默认值（有理数，向上取整，避免浮点漂移）。
DEFAULT_SIZE_UPPER_NUM = 6
DEFAULT_SIZE_UPPER_DEN = 5
DEFAULT_DURATION_UPPER_NUM = 3
DEFAULT_DURATION_UPPER_DEN = 2


# ── 安全取值（项目硬约束：边界不裸 int()/str()，避免连接截断）─────────────

def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _as_list(value) -> list:
    return value if isinstance(value, list) else []


def _as_str(value, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        return value
    try:
        return str(value)
    except Exception:                                        # noqa: BLE001
        return default


def _as_int(value, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _as_float(value, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _as_bool(value, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(value, (int, float)):
        return value != 0
    return default


def _text_list(value) -> list:
    """字符串清单：去空、去重、排序，保证输出与输入顺序无关。"""
    out = []
    for raw in _as_list(value):
        text = _as_str(raw).strip()
        if text and text not in out:
            out.append(text)
    return sorted(out)


# ── i18n：只查本模块常量，不 import i18n 运行时，保持纯计算 ─────────────

def localize(text_key: str, lang: str = "zh", **params) -> str:
    """按语种取词条并填充占位符；缺语种回退中文，再缺回退 key 本身。

    首个形参命名为 ``text_key``（不叫 ``key``），避免与调用方变量混淆。
    本函数不读文件、不 import i18n，因此在计划生成阶段调用不会产生 IO。
    """
    entry = I18N_ENTRIES.get(_as_str(text_key))
    if not isinstance(entry, dict):
        return _as_str(text_key)
    template = entry.get(_as_str(lang)) or entry.get("zh") or _as_str(text_key)
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


# ── 估算：有理数上界，向上取整 ────────────────────────────────────────

def _ceil_mul(value: int, numerator: int, denominator: int) -> int:
    value = max(0, _as_int(value, 0))
    numerator = max(1, _as_int(numerator, 1))
    denominator = max(1, _as_int(denominator, 1))
    return (value * numerator + denominator - 1) // denominator


def _estimation_factors(raw) -> dict:
    data = _as_dict(raw)
    size_num = max(1, _as_int(data.get("size_upper_num"), DEFAULT_SIZE_UPPER_NUM))
    size_den = max(1, _as_int(data.get("size_upper_den"), DEFAULT_SIZE_UPPER_DEN))
    time_num = max(1, _as_int(data.get("duration_upper_num"),
                              DEFAULT_DURATION_UPPER_NUM))
    time_den = max(1, _as_int(data.get("duration_upper_den"),
                              DEFAULT_DURATION_UPPER_DEN))
    # 上界不得低于估计值：倍数小于 1 时抬到 1。
    return {
        "size_upper_num": max(size_den, size_num),
        "size_upper_den": size_den,
        "duration_upper_num": max(time_den, time_num),
        "duration_upper_den": time_den,
    }


def _estimate(entry: dict, factors: dict) -> dict:
    size = max(0, _as_int(entry.get("size_bytes"), 0))
    duration = max(0, _as_int(entry.get("duration_ms"), 0))
    size_upper = _ceil_mul(size, factors["size_upper_num"],
                           factors["size_upper_den"])
    duration_upper = _ceil_mul(duration, factors["duration_upper_num"],
                               factors["duration_upper_den"])
    return {
        "size_bytes": {"estimate": size, "upper": max(size, size_upper)},
        "duration_ms": {"estimate": duration,
                        "upper": max(duration, duration_upper)},
    }


def _totals(entries, factors: dict) -> dict:
    size_estimate = size_upper = 0
    duration_estimate = duration_upper = 0
    for entry in entries:
        estimate = _estimate(entry, factors)
        size_estimate += estimate["size_bytes"]["estimate"]
        size_upper += estimate["size_bytes"]["upper"]
        duration_estimate += estimate["duration_ms"]["estimate"]
        duration_upper += estimate["duration_ms"]["upper"]
    return {
        "size_estimate": size_estimate,
        "size_upper": size_upper,
        "duration_estimate": duration_estimate,
        "duration_upper": duration_upper,
    }


def _limit_int(value):
    if value is None:
        return None
    number = _as_int(value, -1)
    return number if number >= 0 else None


def _budget_limits(raw) -> dict:
    budget = _as_dict(raw)
    size_limit = _limit_int(budget.get("size_bytes"))
    if size_limit is None:
        size_limit = _limit_int(budget.get("bytes"))
    if budget.get("duration_ms") is not None:
        time_limit = _limit_int(budget.get("duration_ms"))
    elif budget.get("duration_s") is not None:
        seconds = _as_float(budget.get("duration_s"), 0.0)
        time_limit = int(round(seconds * 1000)) if seconds > 0 else None
    else:
        time_limit = None
    return {"size_bytes": size_limit, "duration_ms": time_limit}


def _budget_violation(totals: dict, budget: dict):
    """返回 ``(原因码, 超出量)``；未超预算返回 ``("", 0)``。体积优先于时间。"""
    size_limit = budget.get("size_bytes")
    if size_limit is not None and totals["size_upper"] > size_limit:
        return REASON_BUDGET_SIZE, totals["size_upper"] - size_limit
    time_limit = budget.get("duration_ms")
    if time_limit is not None and totals["duration_upper"] > time_limit:
        return REASON_BUDGET_TIME, totals["duration_upper"] - time_limit
    return "", 0


# ── 条目归一化与排序 ─────────────────────────────────────────────────

def _duration_ms_of(entry: dict) -> int:
    if entry.get("duration_ms") is not None:
        return max(0, _as_int(entry.get("duration_ms"), 0))
    if entry.get("duration_s") is None:
        return 0
    seconds = _as_float(entry.get("duration_s"), 0.0)
    if seconds != seconds or seconds <= 0:                   # NaN 守卫
        return 0
    return int(round(seconds * 1000))


def _normalize_item(raw, index: int) -> dict:
    entry = _as_dict(raw)
    name = _as_str(entry.get("item")).strip() or "item-%d" % (index + 1)
    return {
        "item": name,
        "kind": _as_str(entry.get("kind")).strip().lower(),
        "action": _as_str(entry.get("action")).strip(),
        "size_bytes": max(0, _as_int(entry.get("size_bytes"), 0)),
        "duration_ms": _duration_ms_of(entry),
        "requires": _text_list(entry.get("requires")),
        "source_requires": _text_list(entry.get("source_requires")),
        "preconditions": _text_list(entry.get("preconditions")),
        "fallback": _as_str(entry.get("fallback")).strip(),
        "critical": _as_bool(entry.get("critical"), False),
        "priority": _as_int(entry.get("priority"), 0),
    }


def _order_key(entry: dict):
    """步骤顺序的唯一依据；与输入列表顺序无关，故可逐字节复算。"""
    return (-entry["priority"], entry["item"], entry["kind"], entry["action"])


# ── 丢弃记录与阻塞依据 ───────────────────────────────────────────────

#: 原因码 → 词条 key。
_REASON_TEXT_KEY = {
    REASON_CAPABILITY_MISSING: "handoff.drop.capability_missing",
    REASON_SOURCE_CAPABILITY_MISSING: "handoff.drop.source_capability_missing",
    REASON_UNSUPPORTED_KIND: "handoff.drop.unsupported_kind",
    REASON_BUDGET_SIZE: "handoff.drop.budget_size_exceeded",
    REASON_BUDGET_TIME: "handoff.drop.budget_time_exceeded",
    REASON_NO_ACTION: "handoff.drop.no_action",
}


def _drop_record(entry: dict, reason_code: str, **params) -> dict:
    text_key = _REASON_TEXT_KEY.get(reason_code, "handoff.drop.no_action")
    rendered = localize(text_key, "zh", item=entry["item"], **params)
    return {
        "item": entry["item"],
        "kind": entry["kind"],
        "reason_code": reason_code,
        "detail_key": text_key,
        "detail": rendered,
        "critical": bool(entry.get("critical")),
        "size_bytes": _as_int(entry.get("size_bytes"), 0),
        "duration_ms": _as_int(entry.get("duration_ms"), 0),
    }


def _blocked_records(rows) -> list:
    records = []
    for row in rows:
        records.append({
            "item": row["item"],
            "reason_code": row["reason_code"],
            "detail_key": row["detail_key"],
            "detail": row["detail"],
            "critical": bool(row["critical"]),
        })
    return records


def _nothing_transferable_record() -> dict:
    text_key = "handoff.blocked.nothing_transferable"
    return {
        "item": None,
        "reason_code": REASON_NOTHING_TRANSFERABLE,
        "detail_key": text_key,
        "detail": localize(text_key, "zh"),
        "critical": False,
    }


# ── 预算门：超预算按优先级降级，不静默裁掉 ────────────────────────────

def _apply_budget(kept, budget: dict, factors: dict):
    """返回 ``(保留项, 预算丢弃记录, 是否发生溢出)``。"""
    if not kept:
        return [], [], False

    flags = [False] * len(kept)
    dropped: list = []
    overflowed = False

    def active() -> list:
        return [entry for index, entry in enumerate(kept) if not flags[index]]

    def drop_at(index: int) -> None:
        nonlocal overflowed
        reason, over = _budget_violation(_totals(active(), factors), budget)
        if not reason:
            return
        flags[index] = True
        overflowed = True
        dropped.append(_drop_record(kept[index], reason, over=over))

    # 第一轮：只动非关键项，从最低优先级（排序尾部）开始。
    for index in range(len(kept) - 1, -1, -1):
        if not _budget_violation(_totals(active(), factors), budget)[0]:
            break
        if kept[index]["critical"]:
            continue
        drop_at(index)

    # 第二轮：非关键项舍完仍超预算，说明关键项自己就放不下，整单阻断。
    for index in range(len(kept) - 1, -1, -1):
        if flags[index]:
            continue
        if not _budget_violation(_totals(active(), factors), budget)[0]:
            break
        drop_at(index)

    return active(), dropped, overflowed


def _budget_report(kept, dropped, budget: dict, factors: dict,
                   overflowed: bool) -> dict:
    totals = _totals(kept, factors)
    size_limit = budget.get("size_bytes")
    time_limit = budget.get("duration_ms")
    return {
        "size_bytes": {
            "limit": size_limit,
            "estimate": totals["size_estimate"],
            "upper": totals["size_upper"],
            "fits": size_limit is None or totals["size_upper"] <= size_limit,
        },
        "duration_ms": {
            "limit": time_limit,
            "estimate": totals["duration_estimate"],
            "upper": totals["duration_upper"],
            "fits": time_limit is None or totals["duration_upper"] <= time_limit,
        },
        "dropped_for_budget": [
            row["item"] for row in dropped
            if row["reason_code"] in BUDGET_REASONS
        ],
        "overflowed": bool(overflowed),
    }


# ── 有序步骤 ─────────────────────────────────────────────────────────

def _build_steps(kept, factors: dict) -> list:
    steps = []
    previous = None
    for position, entry in enumerate(kept, start=1):
        preconditions = set(entry["preconditions"])
        preconditions.add("origin_readable")
        preconditions.add("target_accepting")
        if entry["fallback"]:
            preconditions.add("fallback_available")
        estimate = _estimate(entry, factors)
        fallback_note = None
        if entry["fallback"]:
            fallback_note = localize(
                "handoff.fallback.used", "zh", item=entry["item"],
                missing=", ".join(entry["missing_target"]),
                fallback=entry["fallback"])
        steps.append({
            "step_id": position,
            "item": entry["item"],
            "kind": entry["kind"],
            "action": entry["action"],
            "precondition": sorted(preconditions),
            "rollback_to": previous,
            "fallback": entry["fallback"] or None,
            "fallback_note": fallback_note,
            "degraded": bool(entry["fallback"]),
            "capabilities": {
                "required": list(entry["requires"]),
                "missing": list(entry["missing_target"]),
                "resolved_by": "fallback" if entry["fallback"] else "native",
            },
            "size_bytes": estimate["size_bytes"],
            "duration_ms": estimate["duration_ms"],
        })
        previous = position
    return steps


# ── 结论与通知 ───────────────────────────────────────────────────────

def _conclude(normalized, steps, dropped):
    """返回 ``(结论, blocked_code, blocked_by)``；三态在此唯一收口。"""
    critical_drops = [row for row in dropped if row["critical"]]
    if critical_drops:
        only_budget = all(row["reason_code"] in BUDGET_REASONS
                          for row in critical_drops)
        records = _blocked_records(critical_drops)
        for record in records:
            record["summary_key"] = "handoff.blocked.critical_dropped"
            record["summary"] = localize(
                "handoff.blocked.critical_dropped", "zh",
                item=record["item"] or "", reason=record["reason_code"])
        return (HANDOFF_BLOCKED,
                "critical_items_over_budget" if only_budget else "critical_dropped",
                records)
    if normalized and not steps:
        return (HANDOFF_BLOCKED, REASON_NOTHING_TRANSFERABLE,
                _blocked_records(dropped) + [_nothing_transferable_record()])
    if dropped:
        return HANDOFF_PARTIAL, "", []
    return HANDOFF_FULL, "", []


def _notice(conclusion: str, counts: dict, blocked_code: str, blocked_by):
    """返回 ``(message_key, params)``；文案一律走词条，不硬编码在逻辑里。"""
    if counts["items"] == 0:
        return "handoff.plan.empty", {}
    if conclusion == HANDOFF_FULL:
        return "handoff.plan.full", {"items": counts["items"],
                                     "steps": counts["steps"]}
    if conclusion == HANDOFF_PARTIAL:
        return "handoff.plan.partial", {"dropped": counts["dropped"],
                                        "steps": counts["steps"]}
    if blocked_code == "critical_items_over_budget":
        return "handoff.blocked.budget_critical", {}
    if blocked_code == REASON_NOTHING_TRANSFERABLE:
        return "handoff.blocked.nothing_transferable", {}
    reasons = sorted({row["reason_code"] for row in blocked_by})
    return "handoff.plan.blocked", {
        "blocked": len([row for row in blocked_by if row["critical"]]),
        "reasons": ", ".join(reasons),
    }


# ── 主入口：纯函数，无时钟、无 IO ────────────────────────────────────

def plan_handoff(request) -> dict:
    """算出交接计划；同一输入两次调用逐字节相同。

    ``request`` 只需是 dict-like（非 dict 按空请求处理）。关键字段：
      ``items``        每个条目含 ``item`` / ``kind`` / ``size_bytes`` /
                       ``duration_ms``（或 ``duration_s``）/ ``requires``（目标能力）/
                       ``source_requires`` / ``preconditions`` / ``fallback`` /
                       ``critical`` / ``priority`` / ``action``；
      ``source_caps``  源设备能力清单；
      ``target_caps``  目标设备能力清单；
      ``budget``       ``size_bytes`` 与 ``duration_ms``（或 ``duration_s``），缺省视为不限；
      ``estimates``    上界倍数（``*_upper_num`` / ``*_upper_den``）。

    返回里三个承诺彼此独立，不要互相代读：
      ``conclusion``     整单能不能执行（full / partial / blocked）；
      ``is_empty``       本次条目数是否为 0，与 ``full`` 无关（空任务也是 full）；
      ``fallback_used``  是否有步骤走了替代方案，与 ``full`` 无关（full 也可能是降级形态）。
    """
    req = _as_dict(request)
    raw_items = _as_list(req.get("items"))
    normalized = [_normalize_item(raw, index)
                  for index, raw in enumerate(raw_items)]
    normalized.sort(key=_order_key)

    source_caps = set(_text_list(req.get("source_caps")))
    target_caps = set(_text_list(req.get("target_caps")))
    budget = _budget_limits(req.get("budget"))
    factors = _estimation_factors(req.get("estimates"))

    kept: list = []
    dropped: list = []
    for entry in normalized:
        if entry["kind"] not in KINDS:
            dropped.append(_drop_record(entry, REASON_UNSUPPORTED_KIND,
                                        kind=entry["kind"] or "-"))
            continue
        missing_source = [cap for cap in entry["source_requires"]
                          if cap not in source_caps]
        if missing_source:
            dropped.append(_drop_record(entry, REASON_SOURCE_CAPABILITY_MISSING,
                                        missing=", ".join(missing_source)))
            continue
        missing_target = [cap for cap in entry["requires"]
                          if cap not in target_caps]
        if missing_target and not entry["fallback"]:
            dropped.append(_drop_record(entry, REASON_CAPABILITY_MISSING,
                                        missing=", ".join(missing_target)))
            continue
        action = entry["action"] or ACTION_BY_KIND.get(entry["kind"], "")
        if not action:
            dropped.append(_drop_record(entry, REASON_NO_ACTION))
            continue
        prepared = dict(entry)
        prepared["action"] = action
        prepared["missing_target"] = missing_target
        kept.append(prepared)

    kept, budget_dropped, overflowed = _apply_budget(kept, budget, factors)
    dropped.extend(budget_dropped)
    steps = _build_steps(kept, factors)

    conclusion, blocked_code, blocked_by = _conclude(normalized, steps, dropped)
    total_units = len(normalized)
    counts = {
        "items": total_units,
        "steps": len(steps),
        "dropped": len(dropped),
        "degraded_steps": len([step for step in steps if step["degraded"]]),
    }
    message_key, params = _notice(conclusion, counts, blocked_code, blocked_by)
    return {
        "schema": SCHEMA,
        "version": VERSION,
        "handoff_id": _as_str(req.get("handoff_id")),
        "origin": _as_str(req.get("origin")),
        "target": _as_str(req.get("target")),
        "conclusion": conclusion,
        # 「有没有内容」与 conclusion 正交：空任务同样是 full。
        "total_units": total_units,
        "is_empty": total_units == 0,
        # 「形态有没有降级」与 conclusion 正交：full 也可能走了 fallback。
        "fallback_used": any(step["degraded"] for step in steps),
        "message_key": message_key,
        "message_params": params,
        "notice": localize(message_key, "zh", **params),
        "steps": steps,
        "dropped": dropped,
        "blocked_code": blocked_code,
        "blocked_by": blocked_by,
        "budget": _budget_report(kept, dropped, budget, factors, overflowed),
        "estimation": dict(factors),
        "counts": counts,
    }


def plan_json(request) -> str:
    """规范化 JSON（键排序、紧凑分隔、保留非 ASCII）；用于逐字节比对与缓存。"""
    return json.dumps(plan_handoff(request), ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


# ── 词条：文案唯一来源；占位符跨语种一致 ──────────────────────────────
I18N_ENTRIES = {
    "handoff.plan.full": {
        "zh": "交接计划已生成：共 {items} 项、{steps} 步，全部可迁移。",
        "en": "Handoff plan ready: {items} item(s), {steps} step(s), all transferable.",
        "ja": "引き継ぎ計画を作成しました：{items} 項目・{steps} ステップ、すべて移行可能です。",
        "ko": "인계 계획이 생성되었습니다: {items}개 항목, {steps}단계, 모두 이전 가능합니다.",
        "es": "Plan de traspaso listo: {items} elemento(s), {steps} paso(s), todo transferible.",
        "fr": "Plan de transfert prêt : {items} élément(s), {steps} étape(s), tout transférable.",
        "de": "Übergabeplan bereit: {items} Element(e), {steps} Schritt(e), alles übertragbar.",
        "ru": "План передачи готов: элементов {items}, шагов {steps}, всё переносимо.",
        "pt": "Plano de transferência pronto: {items} item(ns), {steps} passo(s), tudo transferível.",
        "zh-TW": "交接計畫已產生：共 {items} 項、{steps} 步，全部可移轉。",
    },
    "handoff.plan.partial": {
        "zh": "交接计划部分可执行：{dropped} 项无法迁移（见 dropped 清单），其余 {steps} 步可执行。",
        "en": "Handoff plan is partial: {dropped} item(s) cannot be transferred (see dropped), {steps} step(s) can run.",
        "ja": "引き継ぎ計画は一部のみ実行可能です：{dropped} 項目が移行できません（dropped 参照）、残り {steps} ステップは実行できます。",
        "ko": "인계 계획은 일부만 실행 가능합니다: {dropped}개 항목을 이전할 수 없으며(dropped 참조), 나머지 {steps}단계는 실행할 수 있습니다.",
        "es": "El plan de traspaso es parcial: {dropped} elemento(s) no se pueden transferir (ver dropped); {steps} paso(s) sí pueden ejecutarse.",
        "fr": "Le plan de transfert est partiel : {dropped} élément(s) non transférable(s) (voir dropped) ; {steps} étape(s) exécutable(s).",
        "de": "Der Übergabeplan ist teilweise ausführbar: {dropped} Element(e) nicht übertragbar (siehe dropped), {steps} Schritt(e) ausführbar.",
        "ru": "План передачи частичный: {dropped} элемент(ов) перенести нельзя (см. dropped), выполнимо шагов: {steps}.",
        "pt": "O plano de transferência é parcial: {dropped} item(ns) não transferível(is) (ver dropped); {steps} passo(s) executável(is).",
        "zh-TW": "交接計畫部分可執行：{dropped} 項無法移轉（見 dropped 清單），其餘 {steps} 步可執行。",
    },
    "handoff.plan.blocked": {
        "zh": "交接被阻断：{blocked} 个关键项无法迁移（{reasons}）；请补齐目标能力或放宽预算后重试。",
        "en": "Handoff blocked: {blocked} critical item(s) cannot be transferred ({reasons}); add the missing target capability or raise the budget, then retry.",
        "ja": "引き継ぎはブロックされました：{blocked} 件の重要項目が移行できません（{reasons}）。対象能力を補うか予算を広げて再試行してください。",
        "ko": "인계가 차단되었습니다: 중요 항목 {blocked}개를 이전할 수 없습니다({reasons}). 대상 능력을 보완하거나 예산을 늘린 뒤 다시 시도하십시오.",
        "es": "Traspaso bloqueado: {blocked} elemento(s) crítico(s) no transferible(s) ({reasons}); complete la capacidad destino o amplíe el presupuesto y reintente.",
        "fr": "Transfert bloqué : {blocked} élément(s) critique(s) non transférable(s) ({reasons}) ; ajoutez la capacité cible ou augmentez le budget, puis réessayez.",
        "de": "Übergabe blockiert: {blocked} kritische(s) Element(e) nicht übertragbar ({reasons}); ergänzen Sie die Zielfähigkeit oder erhöhen Sie das Budget und versuchen Sie erneut.",
        "ru": "Передача заблокирована: критических элементов нельзя перенести: {blocked} ({reasons}); добавьте нужную возможность цели или увеличьте бюджет и повторите.",
        "pt": "Transferência bloqueada: {blocked} item(ns) crítico(s) não transferível(is) ({reasons}); adicione a capacidade de destino ou aumente o orçamento e tente novamente.",
        "zh-TW": "交接被阻斷：{blocked} 個關鍵項無法移轉（{reasons}）；請補齊目標能力或放寬預算後重試。",
    },
    "handoff.plan.empty": {
        "zh": "没有需要交接的内容：计划为空，未产生任何步骤。",
        "en": "Nothing to hand off: the plan is empty and contains no steps.",
        "ja": "引き継ぐ内容がありません：計画は空で、ステップはありません。",
        "ko": "인계할 내용이 없습니다: 계획이 비어 있고 단계가 없습니다.",
        "es": "No hay nada que traspasar: el plan está vacío y sin pasos.",
        "fr": "Rien à transférer : le plan est vide et ne contient aucune étape.",
        "de": "Nichts zu übergeben: Der Plan ist leer und enthält keine Schritte.",
        "ru": "Передавать нечего: план пуст и не содержит шагов.",
        "pt": "Nada para transferir: o plano está vazio e sem passos.",
        "zh-TW": "沒有需要交接的內容：計畫為空，未產生任何步驟。",
    },
    "handoff.drop.capability_missing": {
        "zh": "{item}：目标设备缺少能力 {missing}，且未提供替代方案，整步不迁移。",
        "en": "{item}: the target lacks capability {missing} and no fallback is given, so this step is not migrated.",
        "ja": "{item}：対象に能力 {missing} がなく、代替手段もないため、このステップは移行しません。",
        "ko": "{item}: 대상에 능력 {missing} 이(가) 없고 대체안도 없어 해당 단계를 이전하지 않습니다.",
        "es": "{item}: el destino carece de la capacidad {missing} y no hay alternativa, por lo que este paso no se migra.",
        "fr": "{item} : la cible ne dispose pas de la capacité {missing} et aucune alternative n'est fournie, donc cette étape n'est pas migrée.",
        "de": "{item}: Dem Ziel fehlt die Fähigkeit {missing} und es gibt keine Alternative, daher wird dieser Schritt nicht übertragen.",
        "ru": "{item}: у цели нет возможности {missing}, альтернатива не задана — шаг не переносится.",
        "pt": "{item}: o destino não tem a capacidade {missing} e não há alternativa, então este passo não é migrado.",
        "zh-TW": "{item}：目標裝置缺少能力 {missing}，且未提供替代方案，整步不移轉。",
    },
    "handoff.drop.source_capability_missing": {
        "zh": "{item}：源设备缺少能力 {missing}，读不出来，该项不迁移。",
        "en": "{item}: the source lacks capability {missing}, so the item cannot be read and is not migrated.",
        "ja": "{item}：ソースに能力 {missing} がなく読み出せないため、この項目は移行しません。",
        "ko": "{item}: 원본에 능력 {missing} 이(가) 없어 읽을 수 없으므로 해당 항목을 이전하지 않습니다.",
        "es": "{item}: el origen carece de la capacidad {missing}, no se puede leer y el elemento no se migra.",
        "fr": "{item} : la source ne dispose pas de la capacité {missing}, l'élément est illisible et n'est pas migré.",
        "de": "{item}: Der Quelle fehlt die Fähigkeit {missing}, das Element ist nicht lesbar und wird nicht übertragen.",
        "ru": "{item}: у источника нет возможности {missing}, элемент не читается и не переносится.",
        "pt": "{item}: a origem não tem a capacidade {missing}, o item não pode ser lido e não é migrado.",
        "zh-TW": "{item}：來源裝置缺少能力 {missing}，讀不出來，該項不移轉。",
    },
    "handoff.drop.unsupported_kind": {
        "zh": "{item}：未知迁移类型 {kind}，不猜着搬，该项不迁移。",
        "en": "{item}: unknown transfer kind {kind}; it is not guessed, so the item is not migrated.",
        "ja": "{item}：不明な移行種別 {kind} のため推測せず、この項目は移行しません。",
        "ko": "{item}: 알 수 없는 이전 유형 {kind} 이므로 추측하지 않고 해당 항목을 이전하지 않습니다.",
        "es": "{item}: tipo de transferencia desconocido {kind}; no se adivina, el elemento no se migra.",
        "fr": "{item} : type de transfert inconnu {kind} ; aucune supposition, l'élément n'est pas migré.",
        "de": "{item}: unbekannte Übertragungsart {kind}; es wird nicht geraten, das Element wird nicht übertragen.",
        "ru": "{item}: неизвестный тип переноса {kind}; угадывать не будем, элемент не переносится.",
        "pt": "{item}: tipo de transferência desconhecido {kind}; não se adivinha, o item não é migrado.",
        "zh-TW": "{item}：未知移轉類型 {kind}，不猜著搬，該項不移轉。",
    },
    "handoff.drop.budget_size_exceeded": {
        "zh": "{item}：体积上界使总量超出目标预算 {over} 字节，按优先级舍弃该项。",
        "en": "{item}: size upper bound exceeds the target budget by {over} bytes, so this item is dropped by priority.",
        "ja": "{item}：サイズ上限が対象予算を {over} バイト超過するため、優先度順にこの項目を除外します。",
        "ko": "{item}: 크기 상한이 대상 예산을 {over}바이트 초과하여 우선순위에 따라 이 항목을 제외합니다.",
        "es": "{item}: el límite superior de tamaño excede el presupuesto destino en {over} bytes; se descarta por prioridad.",
        "fr": "{item} : la borne haute de taille dépasse le budget cible de {over} octets ; l'élément est écarté par priorité.",
        "de": "{item}: Die Größengrenze überschreitet das Zielbudget um {over} Byte; das Element wird nach Priorität verworfen.",
        "ru": "{item}: верхняя граница размера превышает бюджет цели на {over} байт; элемент отбрасывается по приоритету.",
        "pt": "{item}: o limite superior de tamanho excede o orçamento do destino em {over} bytes; o item é descartado por prioridade.",
        "zh-TW": "{item}：體積上界使總量超出目標預算 {over} 位元組，依優先度捨棄該項。",
    },
    "handoff.drop.budget_time_exceeded": {
        "zh": "{item}：耗时上界使总量超出目标预算 {over} 毫秒，按优先级舍弃该项。",
        "en": "{item}: duration upper bound exceeds the target budget by {over} ms, so this item is dropped by priority.",
        "ja": "{item}：所要時間の上限が対象予算を {over} ミリ秒超過するため、優先度順にこの項目を除外します。",
        "ko": "{item}: 소요 시간 상한이 대상 예산을 {over}밀리초 초과하여 우선순위에 따라 이 항목을 제외합니다.",
        "es": "{item}: el límite superior de duración excede el presupuesto destino en {over} ms; se descarta por prioridad.",
        "fr": "{item} : la borne haute de durée dépasse le budget cible de {over} ms ; l'élément est écarté par priorité.",
        "de": "{item}: Die Zeitgrenze überschreitet das Zielbudget um {over} ms; das Element wird nach Priorität verworfen.",
        "ru": "{item}: верхняя граница времени превышает бюджет цели на {over} мс; элемент отбрасывается по приоритету.",
        "pt": "{item}: o limite superior de duração excede o orçamento do destino em {over} ms; o item é descartado por prioridade.",
        "zh-TW": "{item}：耗時上界使總量超出目標預算 {over} 毫秒，依優先度捨棄該項。",
    },
    "handoff.drop.no_action": {
        "zh": "{item}：没有可执行动作，该项不迁移。",
        "en": "{item}: no executable action, so the item is not migrated.",
        "ja": "{item}：実行可能な動作がないため、この項目は移行しません。",
        "ko": "{item}: 실행 가능한 동작이 없어 해당 항목을 이전하지 않습니다.",
        "es": "{item}: no hay acción ejecutable, el elemento no se migra.",
        "fr": "{item} : aucune action exécutable, l'élément n'est pas migré.",
        "de": "{item}: keine ausführbare Aktion, das Element wird nicht übertragen.",
        "ru": "{item}: нет исполняемого действия, элемент не переносится.",
        "pt": "{item}: nenhuma ação executável, o item não é migrado.",
        "zh-TW": "{item}：沒有可執行動作，該項不移轉。",
    },
    "handoff.fallback.used": {
        "zh": "{item}：目标缺少能力 {missing}，改用替代方案：{fallback}。",
        "en": "{item}: target lacks capability {missing}; using fallback: {fallback}.",
        "ja": "{item}：対象に能力 {missing} がないため、代替手段を使用します：{fallback}。",
        "ko": "{item}: 대상에 능력 {missing} 이(가) 없어 대체안을 사용합니다: {fallback}.",
        "es": "{item}: el destino carece de la capacidad {missing}; se usa la alternativa: {fallback}.",
        "fr": "{item} : la cible ne dispose pas de la capacité {missing} ; utilisation de l'alternative : {fallback}.",
        "de": "{item}: Dem Ziel fehlt die Fähigkeit {missing}; Alternative wird genutzt: {fallback}.",
        "ru": "{item}: у цели нет возможности {missing}; используется альтернатива: {fallback}.",
        "pt": "{item}: o destino não tem a capacidade {missing}; usando alternativa: {fallback}.",
        "zh-TW": "{item}：目標缺少能力 {missing}，改用替代方案：{fallback}。",
    },
    "handoff.blocked.critical_dropped": {
        "zh": "关键项 {item} 无法迁移（{reason}），整个交接不可执行。",
        "en": "Critical item {item} cannot be transferred ({reason}); the whole handoff cannot run.",
        "ja": "重要項目 {item} を移行できません（{reason}）。引き継ぎ全体を実行できません。",
        "ko": "중요 항목 {item} 을(를) 이전할 수 없습니다({reason}). 전체 인계를 실행할 수 없습니다.",
        "es": "El elemento crítico {item} no se puede transferir ({reason}); todo el traspaso queda inejecutable.",
        "fr": "L'élément critique {item} n'est pas transférable ({reason}) ; tout le transfert est inexploitable.",
        "de": "Kritisches Element {item} nicht übertragbar ({reason}); die gesamte Übergabe ist nicht ausführbar.",
        "ru": "Критический элемент {item} перенести нельзя ({reason}); вся передача невыполнима.",
        "pt": "O item crítico {item} não é transferível ({reason}); toda a transferência fica inexequível.",
        "zh-TW": "關鍵項 {item} 無法移轉（{reason}），整個交接不可執行。",
    },
    "handoff.blocked.budget_critical": {
        "zh": "关键项合计体积/耗时上界已超预算，舍弃次要项也解决不了，交接被阻断。",
        "en": "Critical items alone exceed the budget in size or time; dropping minor items cannot help, so the handoff is blocked.",
        "ja": "重要項目だけでサイズ／時間の上限が予算を超えており、次要項を外しても解決しないため、引き継ぎをブロックします。",
        "ko": "중요 항목만으로 크기/시간 상한이 예산을 초과하여 보조 항목을 제외해도 해결되지 않으므로 인계를 차단합니다.",
        "es": "Los elementos críticos por sí solos exceden el presupuesto de tamaño o tiempo; descartar los menores no ayuda, el traspaso queda bloqueado.",
        "fr": "Les éléments critiques dépassent à eux seuls le budget de taille ou de durée ; écarter les mineurs n'aide pas, le transfert est bloqué.",
        "de": "Allein die kritischen Elemente überschreiten das Größen-/Zeitbudget; kleinere Elemente zu verwerfen hilft nicht, die Übergabe ist blockiert.",
        "ru": "Критические элементы сами превышают бюджет по размеру или времени; отбрасывание второстепенных не поможет, передача заблокирована.",
        "pt": "Somente os itens críticos já excedem o orçamento de tamanho ou tempo; descartar os menores não resolve, a transferência é bloqueada.",
        "zh-TW": "關鍵項合計體積／耗時上界已超預算，捨棄次要項也解決不了，交接被阻斷。",
    },
    "handoff.blocked.nothing_transferable": {
        "zh": "没有任何一项能迁移，计划为空，按阻断处理。",
        "en": "Nothing is transferable, so the plan is empty and treated as blocked.",
        "ja": "移行できる項目が一つもないため、計画は空でブロック扱いです。",
        "ko": "이전 가능한 항목이 하나도 없어 계획이 비어 있으며 차단으로 처리합니다.",
        "es": "Nada es transferible; el plan queda vacío y se trata como bloqueado.",
        "fr": "Rien n'est transférable ; le plan est vide et traité comme bloqué.",
        "de": "Nichts ist übertragbar; der Plan ist leer und gilt als blockiert.",
        "ru": "Переносить нечего; план пуст и считается заблокированным.",
        "pt": "Nada é transferível; o plano fica vazio e é tratado como bloqueado.",
        "zh-TW": "沒有任何一項能移轉，計畫為空，按阻斷處理。",
    },
}
