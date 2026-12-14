# -*- coding: utf-8 -*-
"""DAG 计划复用缓存：同目标 + 同工具集 → 复用已存子图。

定位
----
纯内存、纯标准库的**库**，不认识业务也不新增执行入口。调用方把「目标 + 已
规划好的 DAG 子图」交给 :class:`PlanCache`，下次同目标命中就直接拿回子图；
工具集合一变，整库失效。本模块不落盘、不联网、不判断操作系统。

指纹（需求 1）
--------------
``fingerprint = sha256(normalize_goal(goal) + 分隔符 + toolset_version)[:32]``

``normalize_goal`` 依次做：小写化 → 去掉全部空白 → 去掉首尾标点/引号 →
循环剥离首尾礼貌语（``请`` / ``帮我`` / ``please`` / ``por favor`` …）。
「去空白」按需求字面执行（含中英文内部空白），因此 ``修复 登录`` 与
``修复登录`` 同指纹；代价是 ``fix login`` 与 ``fixlogin`` 也同指纹，这是
显式选择的归一化口径，不是缺陷。

工具集版本用 :func:`compute_toolset_version` 生成：对 ``name`` + ``version``
排序后整体哈希。只给名字时，**新增/删除**会改变指纹，但同名的实现改动
（增删改里的「改」）检测不到 —— 调用方必须把版本/摘要作为 descriptor 传进来，
本模块不猜文件 mtime，也不读工具源码。

失效策略（需求 2，只有三条）
----------------------------
1. **TTL**：``ttl_s`` 秒后过期；``ttl_s <= 0`` 表示不按时间过期。
2. **显式失效**：``invalidate(goal)`` 只删该目标对应条目，返回是否真的删到。
3. **工具集合变更即整体失效**：``set_toolset(new_version)`` 与当前版本不同时，
   先清空全部条目再切换版本（工具增、删、改都必须由调用方反映到版本号里）。

过期条目在下次缓存操作时惰性回收；**不做 LRU/容量淘汰**，因为需求只授权了
上面三条失效策略，多一条就多一种「为什么没了」的解释成本。

命中率统计（需求 3）
--------------------
``hits`` / ``misses`` / ``invalidations`` 是**三个独立维度**，禁止合并成
「使用了缓存 N 次」：

* ``hits``        —— ``get`` 命中了存活条目（按次计）；
* ``misses``      —— ``get`` 没拿到东西（按次计，含条目已过期的情况）；
* ``invalidations`` —— 被三条策略移除的**条目数**（按条计），并按
  ``ttl`` / ``explicit`` / ``toolset`` 分因。一次 TTL 过期既让当次 ``get``
  记一次 ``miss``，又让该条目记一次 ``invalidations.ttl``：这两个数回答的
  不是同一个问题，不允许相互替代。

另有 ``rejected``：``put`` 因计划不可缓存而拒收的次数（见下节）。它既不是
命中也不是失效，单列以免把「拒收」混进命中率。

明确不该缓存的场景（需求 4，实现里直接拒收）
--------------------------------------------
1. **含一次性外部副作用**的计划：发消息、下单、转账、删文件、调不可重放
   接口等，重放一次就多一次真实副作用。识别方式：计划或节点显式声明
   ``one_off=True`` / ``side_effect="one_off"``，或 ``side_effects`` 列表里
   出现一次性标记（``irreversible`` / ``non_idempotent`` / ``一次性`` …）。
2. **含审批节点的计划**：审批（人工确认/权限询问）每次执行都必须重新问人，
   缓存会把「这次没人点过确认」伪装成「已批准」。识别方式：节点
   ``kind/type/action`` 属于审批类，或 ``requires_approval`` /
   ``approval`` 为真。
3. **调用方显式标记**：计划或节点写 ``cacheable=False``。

命中上述任一情形，``put`` 抛 :class:`UncacheablePlanError` 并给出原因，
**不做「先存着、命中时再拒」的折中** —— 存进去就已经给了别人误用的机会。
读缓存的一方不需要重复判断：能进缓存的一定是允许复用的计划。

计划内容只接受纯 JSON（dict / list / str / 有限数值 / bool / None）；
遇到句柄、Mock、生成器、set、环引用、NaN/Inf、非字符串键，直接抛
:class:`PlanCacheError` 并点名键路径，**不做 ``default=str`` 静默降级**。
``get`` 返回深拷贝，调用方改返回值不会污染缓存内的原件。

线程安全：所有读写都在同一把 ``threading.Lock`` 内完成，可被 TUI 线程与
工作线程同时使用。零第三方依赖；不判断 ``os.name`` / ``platform.system``。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from typing import Any, Mapping, Optional

__all__ = [
    "SCHEMA",
    "DEFAULT_TTL_S",
    "PlanCache",
    "PlanCacheError",
    "UncacheablePlanError",
    "compute_toolset_version",
    "normalize_goal",
    "uncacheable_reason",
]

#: 缓存口径标识；用于统计快照自证，不参与指纹。
SCHEMA = "xlly.plan_cache/1"

#: 默认 TTL（秒）；``<= 0`` 表示不按时间过期。
DEFAULT_TTL_S = 300.0

#: 指纹里的字段分隔符：选不可打印字符，避免目标文本与版本号拼接后撞车。
_SEP = "\x1f"

# ── 目标归一化 ────────────────────────────────────────────────────

_WS_RE = re.compile(r"\s+")
_EDGE_PUNCT_RE = re.compile(
    r"^[\s。．.!！?？;；,，、~～…\"'“”‘’「」『』()（）\[\]【】]+"
    r"|[\s。．.!！?？;；,，、~～…\"'“”‘’「」『』()（）\[\]【】]+$")

#: 首部礼貌语（按长度倒序匹配，保证 ``请帮我`` 优先于 ``请``）。
_POLITE_PREFIXES = tuple(sorted({
    "麻烦你", "麻烦您", "麻烦", "请帮忙", "请帮我", "帮我", "帮忙", "拜托",
    "劳驾", "请", "please", "could you", "would you", "can you", "kindly",
    "por favor", "s'il vous plaît", "svp", "bitte", "пожалуйста",
    "お願いします", "お願い", "부탁합니다", "부탁",
}, key=len, reverse=True))

#: 尾部礼貌语（同上）。
_POLITE_SUFFIXES = tuple(sorted({
    "谢谢你", "谢谢", "多谢", "感谢", "好吗", "可以吗", "好不好", "行吗",
    "please", "thanks", "thank you", "por favor", "gracias", "merci",
    "danke", "спасибо", "obrigado", "obrigada", "お願いします",
    "감사합니다", "고마워요", "謝謝", "唔該",
}, key=len, reverse=True))

#: 归一化时最多剥离几轮首尾礼貌语/标点；防止自定义语料互相咬尾成死循环。
_MAX_STRIP_ROUNDS = 8


def _tr(key: str, fallback: str, **kw) -> str:
    """i18n 取词；缺 key 时退回英文兜底（与 ``core/task_graph.py`` 同口径）。"""
    try:
        from ..i18n import t as _t
        text = _t(key, **kw)
        if text != key:
            return text
    except Exception:                                        # noqa: BLE001
        pass
    try:
        return fallback.format(**kw)
    except (KeyError, IndexError, ValueError):
        return fallback


def normalize_goal(goal) -> str:
    """把目标文本归一成指纹基串；空目标直接报错（不返回空串冒充成功）。

    归一顺序：小写 → 去全部空白 → 去首尾标点/引号 → 循环剥离首尾礼貌语。
    """
    if not isinstance(goal, str):
        raise PlanCacheError(_tr(
            "plan_cache.error.empty_goal",
            "goal must be a non-empty string, got {type}",
            type=type(goal).__name__))
    text = _WS_RE.sub("", goal.strip().lower())
    for _ in range(_MAX_STRIP_ROUNDS):
        before = text
        text = _EDGE_PUNCT_RE.sub("", text)
        for prefix in _POLITE_PREFIXES:
            if text.startswith(prefix):
                text = text[len(prefix):]
                break
        for suffix in _POLITE_SUFFIXES:
            if text.endswith(suffix):
                text = text[:-len(suffix)]
                break
        if text == before:
            break
    if not text:
        raise PlanCacheError(_tr(
            "plan_cache.error.empty_goal",
            "goal must be a non-empty string, got {type}",
            type=type(goal).__name__))
    return text


# ── 异常 ──────────────────────────────────────────────────────────

class PlanCacheError(ValueError):
    """缓存条目或入参不合法；调用方必须按失败处理。"""


class UncacheablePlanError(PlanCacheError):
    """计划属于「不该缓存」的场景，``put`` 拒收（不是命中率问题）。"""


# ── 工具集版本 ────────────────────────────────────────────────────

def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def _tool_pair(item):
    """``(name, descriptor)``；支持字符串、二元组、带 name/version 的对象。"""
    if isinstance(item, str):
        return item, ""
    if isinstance(item, (tuple, list)) and len(item) == 2:
        return str(item[0]), "" if item[1] is None else str(item[1])
    name = getattr(item, "name", None)
    if name is not None:
        version = getattr(item, "version", getattr(item, "descriptor", ""))
        return str(name), "" if version is None else str(version)
    raise PlanCacheError(_tr(
        "plan_cache.error.tool_item",
        "tool item must be a name, a (name, version) pair or an object with "
        "name/version, got {type}", type=type(item).__name__))


def compute_toolset_version(tools) -> str:
    """由工具集合算稳定版本号：``name + descriptor`` 排序后整体哈希。

    传 ``Mapping``（name → version）或任意可迭代的 name / ``(name, version)``。
    顺序无关；**同名实现改动只有在 descriptor 变化时才算「变」**——只传名字
    时「增/删」可变、「改」不可变，调用方要覆盖「改」就必须给版本摘要。
    """
    if isinstance(tools, Mapping):
        pairs = [(str(k), "" if v is None else str(v)) for k, v in tools.items()]
    else:
        try:
            pairs = [_tool_pair(item) for item in tools]
        except TypeError:
            raise PlanCacheError(_tr(
                "plan_cache.error.tool_iterable",
                "tools must be a mapping or an iterable, got {type}",
                type=type(tools).__name__))
    lines = sorted("%s\t%s" % (name, version) for name, version in pairs)
    return "ts-" + _digest("\n".join(lines))


# ── 计划结构判读 ──────────────────────────────────────────────────

#: 一次性/不可重放副作用的标记词（先归一成小写、连字符转下划线）。
_ONE_OFF_MARKERS = frozenset({
    "one_off", "oneoff", "one_time", "one-time", "once", "single_use",
    "non_idempotent", "nonidempotent", "irreversible", "externally_once",
    "一次性", "不可重放", "不可逆",
})

#: 审批类节点类型（人工确认 / 权限询问）。
_APPROVAL_KINDS = frozenset({
    "approval", "human_approval", "confirm", "confirmation", "permission",
    "ask_user", "user_approval", "approve", "review_required",
})


def _field(obj, name, default=None):
    """节点既可能是 dict，也可能是带同名属性的对象。"""
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _marker(value) -> str:
    if value is None:
        return ""
    return str(value).strip().lower().replace("-", "_")


def _is_one_off_marker(text: str) -> bool:
    return text in _ONE_OFF_MARKERS


def _flag(value) -> bool:
    """把 ``True`` / ``1`` / ``"yes"`` 之类解析成布尔；``"false"`` 不算真。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value > 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "y"}
    return bool(value)


def _has_one_off(value) -> bool:
    """递归判读副作用声明：字符串、对象、列表都接受。"""
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return _is_one_off_marker(_marker(value))
    if isinstance(value, Mapping):
        for key in ("kind", "effect", "mode", "type", "side_effect"):
            if key in value and _has_one_off(value[key]):
                return True
        # ``{"one_off": True}`` 这类直接声明也算。
        return _flag(value.get("one_off"))
    if isinstance(value, (list, tuple, set, frozenset)):
        return any(_has_one_off(item) for item in value)
    return False


def _node_label(node, index) -> str:
    for key in ("id", "node_id", "task_id"):
        value = _field(node, key)
        if isinstance(value, str) and value:
            return value
    return "#%d" % index


def _nodes_of(plan) -> list:
    nodes = _field(plan, "nodes")
    if isinstance(nodes, Mapping):
        return list(nodes.values())
    if isinstance(nodes, (list, tuple)):
        return list(nodes)
    return []


def uncacheable_reason(plan) -> str:
    """返回不可缓存的原因（已 i18n）；可缓存返回空串。**只读，不改入参。**"""
    if not isinstance(plan, Mapping):
        return ""
    if _field(plan, "cacheable") is False:
        return _tr("plan_cache.reject.marked",
                   "plan not cached: plan is explicitly marked cacheable=False")
    if (_flag(_field(plan, "one_off"))
            or _has_one_off(_field(plan, "side_effect"))
            or _has_one_off(_field(plan, "side_effects"))):
        return _tr("plan_cache.reject.side_effect_plan",
                   "plan not cached: plan carries a one-off external side "
                   "effect that must not be replayed")
    if (_flag(_field(plan, "requires_approval"))
            or _flag(_field(plan, "approval"))):
        return _tr("plan_cache.reject.approval",
                   "plan not cached: plan requires human approval; a cached "
                   "run would skip the approval step")
    approval_nodes = []
    for index, node in enumerate(_nodes_of(plan)):
        kind, message = _node_uncacheable(node, index)
        if kind == "approval":
            approval_nodes.append(_node_label(node, index))
        elif kind:
            return message
    if approval_nodes:
        return _tr("plan_cache.reject.approval_nodes",
                   "plan not cached: approval node(s) {nodes} would be skipped "
                   "by a cached run", nodes=", ".join(approval_nodes))
    return ""


def _node_uncacheable(node, index):
    """单节点判读；返回 ``(类别, 可读原因)``，类别空串表示该节点可缓存。

    类别只用于**聚合统计**（多个审批节点合成一条消息），文案由各类别各自的
    i18n key 生成，两者不互相绑定。
    """
    label = _node_label(node, index)
    meta = _field(node, "meta") or {}
    if not isinstance(meta, Mapping):
        meta = {}
    if _field(meta, "cacheable") is False or _field(node, "cacheable") is False:
        return "marked", _tr(
            "plan_cache.reject.marked",
            "plan not cached: plan is explicitly marked cacheable=False")
    one_off = (_flag(_field(meta, "one_off"))
               or _flag(_field(node, "one_off"))
               or _has_one_off(_field(meta, "side_effect"))
               or _has_one_off(_field(meta, "side_effects"))
               or _has_one_off(_field(node, "side_effect")))
    if one_off:
        return "side_effect", _tr(
            "plan_cache.reject.side_effect",
            "plan not cached: node {node} carries a one-off external side "
            "effect that must not be replayed", node=label)
    approval = (_flag(_field(meta, "requires_approval"))
                or _flag(_field(meta, "approval"))
                or _flag(_field(node, "requires_approval")))
    kind = ""
    for key in ("kind", "type", "action"):
        kind = _marker(_field(node, key))
        if kind:
            break
    if approval or kind in _APPROVAL_KINDS:
        return "approval", ""
    return "", ""


# ── 计划 JSON 洁净性 ──────────────────────────────────────────────

def _json_defect(value, path: str, seen) -> Optional[tuple]:
    """返回 ``(键路径, 类型名)``；纯 JSON 返回 ``None``（不静默转字符串）。"""
    if value is None or isinstance(value, (str, bool, int)):
        return None
    if isinstance(value, float):
        return None if math.isfinite(value) else (path, "nan/inf")
    if isinstance(value, Mapping):
        if id(value) in seen:
            return path, "circular reference"
        seen.add(id(value))
        try:
            for key, child in value.items():
                if not isinstance(key, str):
                    return "%s.{key}" % path, "non-string key %r" % (key,)
                bad = _json_defect(child, "%s.%s" % (path, key), seen)
                if bad:
                    return bad
        finally:
            seen.discard(id(value))
        return None
    if isinstance(value, (list, tuple)):
        if id(value) in seen:
            return path, "circular reference"
        seen.add(id(value))
        try:
            for index, child in enumerate(value):
                bad = _json_defect(child, "%s[%d]" % (path, index), seen)
                if bad:
                    return bad
        finally:
            seen.discard(id(value))
        return None
    return path, type(value).__name__


def _plain_plan(plan) -> dict:
    """校验并深拷贝成纯 JSON 对象；不合法直接报错（带键路径）。"""
    if not isinstance(plan, Mapping):
        raise PlanCacheError(_tr(
            "plan_cache.error.not_object",
            "plan must be a JSON object (dict), got {type}",
            type=type(plan).__name__))
    bad = _json_defect(plan, "plan", set())
    if bad:
        raise PlanCacheError(_tr(
            "plan_cache.error.unserializable",
            "plan contains a non-JSON value at {path} ({type}); refuse to "
            "cache it instead of silently stringifying", path=bad[0],
            type=bad[1]))
    try:
        return json.loads(json.dumps(dict(plan), ensure_ascii=False))
    except (TypeError, ValueError) as exc:
        raise PlanCacheError(_tr(
            "plan_cache.error.unserializable",
            "plan contains a non-JSON value at {path} ({type}); refuse to "
            "cache it instead of silently stringifying", path="plan",
            type=type(exc).__name__))


# ── 条目与缓存 ────────────────────────────────────────────────────

class _Entry:
    """单条缓存记录（只在锁内读写）。"""

    __slots__ = ("fingerprint", "goal", "toolset", "plan", "created_at",
                 "expires_at")

    def __init__(self, fingerprint, goal, toolset, plan, created_at,
                 expires_at):
        self.fingerprint = fingerprint
        self.goal = goal
        self.toolset = toolset
        self.plan = plan
        self.created_at = created_at
        self.expires_at = expires_at


class PlanCache:
    """同目标 + 同工具集 → 复用已存子图；三条失效策略见模块 docstring。"""

    def __init__(self, *, ttl_s: float = DEFAULT_TTL_S, toolset_version="",
                 clock=None):
        self._lock = threading.Lock()
        self._ttl_s = float(ttl_s)
        self._clock = clock if clock is not None else time.monotonic
        self._toolset = "" if toolset_version is None else str(toolset_version)
        self._entries: dict = {}
        self._hits = 0
        self._misses = 0
        #: 三个失效原因分开计条目数，禁止合并。
        self._invalidations = {"ttl": 0, "explicit": 0, "toolset": 0}
        self._toolset_changes = 0
        self._rejected = 0

    # -- 基本信息 --------------------------------------------------

    @property
    def toolset_version(self) -> str:
        with self._lock:
            return self._toolset

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def fingerprint(self, goal) -> str:
        """目标归一化 + 当前工具集版本 → 稳定指纹。"""
        with self._lock:
            return self._fingerprint_locked(goal)

    def _fingerprint_locked(self, goal) -> str:
        return "g-" + _digest(normalize_goal(goal) + _SEP + self._toolset)

    # -- 工具集切换（整体失效）------------------------------------

    def set_toolset(self, version) -> int:
        """切换工具集版本；与旧版不同则**先清空全部条目**，返回被清掉的条数。

        版本相同是空操作。工具增、删、改都必须由调用方体现为版本变化；
        本方法不比较工具清单，只比较版本字符串。
        """
        text = "" if version is None else str(version)
        with self._lock:
            if text == self._toolset:
                return 0
            dropped = self._purge_locked("toolset")
            self._toolset = text
            self._toolset_changes += 1
            return dropped

    # -- 读 / 写 ---------------------------------------------------

    def get(self, goal, *, default=None):
        """命中返回子图深拷贝；未命中返回 ``default``。

        未命中（含条目已过期被回收）记一次 ``misses``；过期条目同时记一次
        ``invalidations.ttl`` —— 两个计数器回答的是不同问题，见模块 docstring。
        """
        now = self._clock()
        with self._lock:
            self._prune_locked(now)
            entry = self._entries.get(self._fingerprint_locked(goal))
            if entry is None:
                self._misses += 1
                return default
            self._hits += 1
            return _copy_plan(entry.plan)

    def put(self, goal, plan) -> str:
        """校验后写入（覆盖同指纹旧条目），返回指纹。

        不可缓存计划抛 :class:`UncacheablePlanError`（计入 ``rejected``），
        非纯 JSON 计划抛 :class:`PlanCacheError`；两者都**不写任何条目**。
        """
        reason = uncacheable_reason(plan)
        if reason:
            with self._lock:
                self._rejected += 1
            raise UncacheablePlanError(reason)
        plain = _plain_plan(plan)
        normalized = normalize_goal(goal)
        now = self._clock()
        with self._lock:
            self._prune_locked(now)
            fingerprint = "g-" + _digest(normalized + _SEP + self._toolset)
            expires_at = None if self._ttl_s <= 0 else now + self._ttl_s
            self._entries[fingerprint] = _Entry(
                fingerprint=fingerprint, goal=normalized,
                toolset=self._toolset, plan=plain, created_at=now,
                expires_at=expires_at)
            return fingerprint

    def invalidate(self, goal) -> bool:
        """显式失效单条；真的删到才算一次 ``invalidations.explicit``。"""
        with self._lock:
            fingerprint = self._fingerprint_locked(goal)
            if self._entries.pop(fingerprint, None) is None:
                return False
            self._invalidations["explicit"] += 1
            return True

    # -- 统计 ------------------------------------------------------

    def stats(self) -> dict:
        """三个独立计数 + 分因拆解；``hit_rate`` 是派生值，不是第四个计数。

        ``entries`` 是**尚未回收**的条目数：TTL 过期但还没被任何 ``get`` /
        ``put`` 碰到的条目仍算在里面，回收时统一记进 ``invalidations.ttl``。
        ``stats`` 自身不做回收，避免「看一眼统计就改了统计」。
        """
        with self._lock:
            hits, misses = self._hits, self._misses
            lookups = hits + misses
            return {
                "schema": SCHEMA,
                "hits": hits,
                "misses": misses,
                "invalidations": sum(self._invalidations.values()),
                "invalidations_by_reason": dict(self._invalidations),
                "rejected": self._rejected,
                "entries": len(self._entries),
                "toolset_version": self._toolset,
                "toolset_changes": self._toolset_changes,
                "hit_rate": (hits / lookups) if lookups else 0.0,
            }

    # -- 内部 ------------------------------------------------------

    def _purge_locked(self, reason: str) -> int:
        """清空全部条目并按原因记账；返回被清掉的条数。"""
        dropped = len(self._entries)
        self._entries.clear()
        if dropped:
            self._invalidations[reason] += dropped
        return dropped

    def _prune_locked(self, now: float) -> int:
        """惰性回收 TTL 过期条目；每条只记一次 ``invalidations.ttl``。"""
        expired = [fp for fp, entry in self._entries.items()
                   if entry.expires_at is not None and now >= entry.expires_at]
        for fingerprint in expired:
            del self._entries[fingerprint]
        if expired:
            self._invalidations["ttl"] += len(expired)
        return len(expired)


def _copy_plan(plan: dict) -> dict:
    """返回与缓存内原件无共享引用的副本。"""
    return json.loads(json.dumps(plan, ensure_ascii=False))
