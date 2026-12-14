# -*- coding: utf-8 -*-
"""配置热更新：校验通过才替换（三段式，绝不回落默认值）。

为什么校验失败必须保留旧配置
----------------------------
校验失败时若回落默认值，等于把用户刚写下的配置静默丢掉：进程还活着、界面还
正常，用户以为新配置生效了，实际跑的是另一套参数。这种故障比启动失败难排查
得多——启动失败至少会留下一条栈，静默回落只会表现为「某个参数怎么调都没用」。
因此本模块的失败路径只有一种：旧配置原样保留，返回结构化错误（``code`` +
``errors``），不提供任何 ``fallback_to_default`` 开关。

为什么不允许部分应用
--------------------
「合法键先换、非法键留着」会让配置处在一个从未被完整校验过的中间态：一半是
新文件、一半是旧文件，任何后续判定都无法回答「这份配置到底对应哪次写入」。
所以要么整体换、要么整体不动：先把候选整体深拷贝成冻结副本，再在锁内用一次
引用替换同时更新 values / version / mtime / history。

三段式
------
1. **读候选**：调用方把候选快照和 mtime 交给 :meth:`ConfigHotReloader.reload`；
   本模块不读文件、不调 ``os.stat``、不读时钟。
2. **全量校验**：校验器对整个候选跑一遍，收集**全部**问题（不是遇到第一条就
   返回）；``check_schema`` 就是这种「一次收全」的实现。
3. **原子替换**：校验全部通过后才深拷贝并在锁内一次性提交；任何一步失败都不
   触碰当前配置。

值比较按类型严格
----------------
``1`` / ``"1"`` / ``True`` 三者互不相等。Python 里 ``1 == True`` 为真，直接
用 ``==`` 做 diff 会把「把整数改成布尔」误判成「没变化」。:func:`strict_equal`
先比 ``type(a) is type(b)``，再递归比较 dict / list / tuple / set；因此
``1`` 与 ``1.0`` 也判为不同——这是显式选择的严格口径，不是缺陷。

注意：Python 的 dict 会把 ``1`` 与 ``True`` 折叠成同一个键，键级别的类型区分
做不到；本模块只保证**值**的类型区分。文档与测试都不应对键级类型区分作承诺。

版本单调
--------
候选版本低于当前版本 -> ``config.version_regression``，显式拒绝并给出 code。
候选版本必须是非负整数；``True`` 不算整数（``isinstance(True, int)`` 为真，
这里显式排除）。「单调递增」在本模块实现为「不允许回退」：``new == old`` 允许
（是否升版本是调用方契约），但会在 ``warnings`` 里给出
``config.version_not_advanced``，不静默。

mtime 与「是否变化」
--------------------
优先取调用方显式传入的 ``changed``；否则若 ``old_mtime`` / ``new_mtime`` 都
给了，用两者是否相等判断；都没有时退回比较新旧快照（类型严格相等）。
本模块只搬运调用方给的数值，不读真实文件时间。

变更历史
--------
只记录**已应用**的变更，默认保留 8 条，超出按 FIFO 丢弃并累加
``history_dropped``；本次替换真的挤掉旧条目时，结果 ``warnings`` 带
``config.history_truncated``，不静默。

零第三方依赖、无线程时钟依赖、无 ``os.name`` / ``sys.platform`` 分支。
本批仅 Windows 实跑；Linux / macOS / Termux 未运行验证。
"""
from __future__ import annotations

import copy
import math
import threading
from collections import deque
from collections.abc import Mapping as _MappingABC
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple

__all__ = [
    "SCHEMA",
    "DEFAULT_HISTORY_LIMIT",
    "VERSION_KEY",
    "CODE_APPLIED",
    "CODE_UNCHANGED",
    "CODE_NOT_MAPPING",
    "CODE_INVALID",
    "CODE_VERSION_REGRESSION",
    "CODE_VERSION_INVALID",
    "CODE_COPY_FAILED",
    "ISSUE_MISSING_KEY",
    "ISSUE_TYPE_MISMATCH",
    "ISSUE_UNKNOWN_KEY",
    "ISSUE_KEY_NOT_STRING",
    "ISSUE_VALIDATOR_RAISED",
    "ISSUE_VALIDATOR_MESSAGE",
    "ISSUE_VALIDATOR_REJECTED",
    "WARNING_HISTORY_TRUNCATED",
    "WARNING_VERSION_NOT_ADVANCED",
    "ConfigDiff",
    "ConfigIssue",
    "ConfigSnapshot",
    "HistoryEntry",
    "ReloadResult",
    "strict_equal",
    "detect_change",
    "diff_configs",
    "check_schema",
    "schema_validator",
    "default_validator",
    "message_key",
    "ConfigHotReloader",
    "I18N_ENTRIES",
]

#: 本模块的对外口径标识，供日志/事件自证。
SCHEMA = "xlly.config_hot_reload/1"

#: 变更历史默认保留条数（按 FIFO 丢弃，超出计数）。
DEFAULT_HISTORY_LIMIT = 8

#: 版本号在候选映射里的约定键名（显式 ``version=`` 参数优先）。
VERSION_KEY = "version"

# ── 结果码：稳定、可断言、可写日志（不是给用户看的自然语言）──────
CODE_APPLIED = "config.applied"
CODE_UNCHANGED = "config.unchanged"
CODE_NOT_MAPPING = "config.not_mapping"
CODE_INVALID = "config.invalid"
CODE_VERSION_REGRESSION = "config.version_regression"
CODE_VERSION_INVALID = "config.version_invalid"
CODE_COPY_FAILED = "config.copy_failed"

# ── 校验问题码：一次校验可以带多条 ─────────────────────────────
ISSUE_MISSING_KEY = "config.missing_key"
ISSUE_TYPE_MISMATCH = "config.type_mismatch"
ISSUE_UNKNOWN_KEY = "config.unknown_key"
ISSUE_KEY_NOT_STRING = "config.key_not_string"
ISSUE_VALIDATOR_RAISED = "config.validator_raised"
ISSUE_VALIDATOR_MESSAGE = "config.validator_message"
ISSUE_VALIDATOR_REJECTED = "config.validator_rejected"

# ── 警告码：不阻断应用，但必须让调用方看见 ──────────────────────
WARNING_HISTORY_TRUNCATED = "config.history_truncated"
WARNING_VERSION_NOT_ADVANCED = "config.version_not_advanced"

_MESSAGE_KEYS: Dict[str, str] = {
    CODE_APPLIED: "core.config_hot_reload.code.applied",
    CODE_UNCHANGED: "core.config_hot_reload.code.unchanged",
    CODE_NOT_MAPPING: "core.config_hot_reload.code.not_mapping",
    CODE_INVALID: "core.config_hot_reload.code.invalid",
    CODE_VERSION_REGRESSION: "core.config_hot_reload.code.version_regression",
    CODE_VERSION_INVALID: "core.config_hot_reload.code.version_invalid",
    CODE_COPY_FAILED: "core.config_hot_reload.code.copy_failed",
    ISSUE_MISSING_KEY: "core.config_hot_reload.issue.missing_key",
    ISSUE_TYPE_MISMATCH: "core.config_hot_reload.issue.type_mismatch",
    ISSUE_UNKNOWN_KEY: "core.config_hot_reload.issue.unknown_key",
    ISSUE_KEY_NOT_STRING: "core.config_hot_reload.issue.key_not_string",
    ISSUE_VALIDATOR_RAISED: "core.config_hot_reload.issue.validator_raised",
    ISSUE_VALIDATOR_MESSAGE: "core.config_hot_reload.issue.validator_message",
    ISSUE_VALIDATOR_REJECTED: "core.config_hot_reload.issue.validator_rejected",
    WARNING_HISTORY_TRUNCATED: "core.config_hot_reload.warning.history_truncated",
    WARNING_VERSION_NOT_ADVANCED:
        "core.config_hot_reload.warning.version_not_advanced",
}

#: 区分「调用方没传 version」与「显式传 None」的哨兵。
_UNSET = object()


def message_key(code: str) -> str:
    """返回结果码 / 问题码 / 警告码对应的 i18n key；未知码返回空串。"""
    return _MESSAGE_KEYS.get(code, "")


def _safe_text(value: Any) -> str:
    """把任意对象转成可放进结构化参数里的短文本；永不抛出。"""
    if isinstance(value, str):
        return value
    try:
        text = repr(value)
    except Exception:  # noqa: BLE001 - 极端对象的 __repr__ 也可能抛错
        return "<unrepresentable>"
    return text


def _spec_types(spec: Any) -> Optional[Tuple[type, ...]]:
    """把 schema 里的类型声明归一成类型元组；不认识返回 None。"""
    if isinstance(spec, type):
        return (spec,)
    if isinstance(spec, (tuple, list, set, frozenset)):
        found = tuple(x for x in spec if isinstance(x, type))
        return found or None
    return None


def _spec_name(spec: Any) -> str:
    """类型声明的可读名字，只用于结构化参数，不产出完整句子。"""
    types = _spec_types(spec)
    if not types:
        return "?"
    return "|".join(t.__name__ for t in types)


def _type_matches(value: Any, types: Tuple[type, ...]) -> bool:
    """**精确类型**匹配：``bool`` 不会因为继承 ``int`` 而冒充整数。"""
    return type(value) in types


def _strict_set_equal(left: Any, right: Any) -> bool:
    """集合的严格相等：元素也要按类型严格匹配（``1`` 不等于 ``True``）。"""
    if len(left) != len(right):
        return False
    remaining = list(right)
    for item in left:
        for index, other in enumerate(remaining):
            if strict_equal(item, other):
                remaining.pop(index)
                break
        else:
            return False
    return True


def strict_equal(left: Any, right: Any) -> bool:
    """类型严格的值相等——**先比类型，再递归比内容**。

    与 ``==`` 的关键差异（这也是本模块存在的理由之一）：

    >>> strict_equal(1, True)     # Python 里 1 == True 为真
    False
    >>> strict_equal(1, "1")
    False
    >>> strict_equal("1", True)
    False
    >>> strict_equal(1, 1.0)      # 严格口径下 int 与 float 也不相等
    False
    >>> strict_equal({"a": [1]}, {"a": [1]})
    True

    支持递归比较 ``Mapping`` / ``list`` / ``tuple`` / ``set`` / ``frozenset``；
    两个 ``NaN`` 视为相等（否则每次 diff 都会把 NaN 当成变化）。其余对象在
    类型相同的前提下退回 ``==``。
    """
    if type(left) is not type(right):
        return False
    if isinstance(left, _MappingABC):
        if set(left.keys()) != set(right.keys()):
            return False
        return all(strict_equal(left[key], right[key]) for key in left)
    if isinstance(left, (list, tuple)):
        if len(left) != len(right):
            return False
        return all(strict_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, (set, frozenset)):
        return _strict_set_equal(left, right)
    if isinstance(left, float) and math.isnan(left):
        return math.isnan(right)
    return left == right


def detect_change(old_snapshot: Any, new_snapshot: Any, *,
                  old_mtime: Optional[float] = None,
                  new_mtime: Optional[float] = None,
                  changed: Optional[bool] = None) -> bool:
    """回答「这次要不要重新加载」，判定优先级固定为：

    1. 调用方显式 ``changed``（非 ``None``）最高优先；
    2. ``old_mtime`` 与 ``new_mtime`` 都非 ``None`` 时，看两者是否相等；
    3. 否则比较新旧快照（:func:`strict_equal`）。

    本函数不读文件、不读时钟；mtime 只是调用方给的两个数。
    """
    if changed is not None:
        return bool(changed)
    if old_mtime is not None and new_mtime is not None:
        return new_mtime != old_mtime
    return not strict_equal(old_snapshot, new_snapshot)


@dataclass(frozen=True)
class ConfigDiff:
    """一次配置变更的顶层键差异；``changed`` 给 ``(旧值, 新值)``。

    差异粒度为**顶层键**：某个嵌套 dict 内部改了一个叶子，会整块出现在
    ``changed[key]`` 的旧值与新值里。这样调用方看到的永远是「这个键从什么
    变成了什么」，不需要自己拼路径。
    """

    added: Dict[Any, Any] = field(default_factory=dict)
    removed: Dict[Any, Any] = field(default_factory=dict)
    changed: Dict[Any, Tuple[Any, Any]] = field(default_factory=dict)

    def is_empty(self) -> bool:
        """三组都为空即无差异。"""
        return not (self.added or self.removed or self.changed)

    def summary(self) -> Dict[str, int]:
        """只给三组计数，便于日志与统计，不携带值。"""
        return {
            "added": len(self.added),
            "removed": len(self.removed),
            "changed": len(self.changed),
        }

    def copy(self) -> "ConfigDiff":
        """深拷贝，避免调用方改返回值污染内部历史。"""
        return ConfigDiff(
            added=copy.deepcopy(self.added),
            removed=copy.deepcopy(self.removed),
            changed=copy.deepcopy(self.changed),
        )

    def to_dict(self) -> Dict[str, Any]:
        """JSON 友好的扁平表示；``changed`` 展开成 old/new 两个字段。"""
        return {
            "added": copy.deepcopy(self.added),
            "removed": copy.deepcopy(self.removed),
            "changed": {
                key: {"old": copy.deepcopy(pair[0]),
                      "new": copy.deepcopy(pair[1])}
                for key, pair in self.changed.items()
            },
        }


@dataclass(frozen=True)
class ConfigIssue:
    """一条结构化校验问题：``code`` 稳定，``params`` 只放渲染占位符。"""

    code: str
    params: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """JSON 友好表示。"""
        return {"code": self.code, "params": dict(self.params)}


def diff_configs(old: Any, new: Any) -> ConfigDiff:
    """按顶层键比较两份配置；非映射一侧按空映射处理。

    比较使用 :func:`strict_equal`，因此 ``1`` -> ``True`` 会出现在 ``changed``
    里，而不是被 ``==`` 误判为未变化。
    """
    old_map = old if isinstance(old, _MappingABC) else {}
    new_map = new if isinstance(new, _MappingABC) else {}
    old_keys = set(old_map.keys())
    new_keys = set(new_map.keys())
    added = {key: copy.deepcopy(new_map[key]) for key in new_keys - old_keys}
    removed = {key: copy.deepcopy(old_map[key]) for key in old_keys - new_keys}
    changed: Dict[Any, Tuple[Any, Any]] = {}
    for key in old_keys & new_keys:
        old_value = old_map[key]
        new_value = new_map[key]
        if not strict_equal(old_value, new_value):
            changed[key] = (copy.deepcopy(old_value), copy.deepcopy(new_value))
    return ConfigDiff(added=added, removed=removed, changed=changed)


def _safe_diff(old: Any, new: Any) -> ConfigDiff:
    """diff 的兜底包装：候选里含不可深拷贝对象时不让 diff 抢先抛异常。

    不可复制本身是 ``config.copy_failed`` 的判据，应该由下一步的冻结探测报出；
    如果这里先抛 ``TypeError``，调用方拿到的就不是结构化结果了。未变化路径
    不需要冻结探测，因此这里退化成空 diff 也不会误导——``changed=False``
    本来就不承诺给出差异。
    """
    try:
        return diff_configs(old, new)
    except Exception:  # noqa: BLE001 - 这里只负责不抛，具体拒绝在后文
        return ConfigDiff()


def check_schema(config: Any, schema: Mapping[Any, Any], *,
                 required: Any = (), allow_unknown: bool = True) -> List[ConfigIssue]:
    """按类型 schema 做**全量**校验，一次收集所有问题。

    - ``schema``：``键 -> 类型`` 或 ``键 -> 类型元组``；
    - ``required``：必填键集合；
    - ``allow_unknown=False``：schema 之外的键也报 ``config.unknown_key``。

    类型匹配是**精确类型**：``int`` 不接受 ``bool``，``str`` 不接受 ``bytes``。
    空配置在 schema 为空、无必填键时是合法的——「整体换成空配置」是明确允许的
    一次替换，不是缺陷。
    """
    if not isinstance(config, _MappingABC):
        return [ConfigIssue(CODE_NOT_MAPPING,
                            {"type_name": type(config).__name__})]
    issues: List[ConfigIssue] = []
    required_keys = set(required)
    # 必填键允许不出现在 schema 里（只要求存在、不限类型）；检查完整集合，
    # 否则「required 里有、schema 里没有」的键会被静默漏检。
    checked = list(schema.keys())
    checked.extend(key for key in required_keys if key not in schema)
    for key in checked:
        if key not in config:
            if key in required_keys:
                issues.append(ConfigIssue(ISSUE_MISSING_KEY,
                                          {"key": _safe_text(key)}))
            continue
        types = _spec_types(schema.get(key))
        if types is None:
            continue
        value = config[key]
        if not _type_matches(value, types):
            issues.append(ConfigIssue(ISSUE_TYPE_MISMATCH, {
                "key": _safe_text(key),
                "expected": _spec_name(schema.get(key)),
                "actual": type(value).__name__,
            }))
    if not allow_unknown:
        allowed = set(schema.keys()) | required_keys
        for key in config:
            if key not in allowed:
                issues.append(ConfigIssue(ISSUE_UNKNOWN_KEY,
                                          {"key": _safe_text(key)}))
    return issues


def schema_validator(schema: Mapping[Any, Any], *, required: Any = (),
                     allow_unknown: bool = True):
    """把 :func:`check_schema` 包成 ``validator(config) -> issues`` 的可调用对象。"""
    def _validate(config: Any) -> List[ConfigIssue]:
        return check_schema(config, schema, required=required,
                            allow_unknown=allow_unknown)
    return _validate


def default_validator(config: Mapping[Any, Any]) -> List[ConfigIssue]:
    """缺省校验器：只要求配置键都是字符串（TOML/JSON 配置的基本前提）。

    它**不**提供默认值，也**不**改写候选；真正的业务 schema 由调用方注入。
    """
    issues: List[ConfigIssue] = []
    for key in config:
        if not isinstance(key, str):
            issues.append(ConfigIssue(ISSUE_KEY_NOT_STRING,
                                      {"key": _safe_text(key)}))
    return issues


def _as_issue(item: Any) -> ConfigIssue:
    """把校验器返回的任意条目归一成 :class:`ConfigIssue`。"""
    if isinstance(item, ConfigIssue):
        return item
    if isinstance(item, _MappingABC):
        code = item.get("code")
        code_text = code if isinstance(code, str) and code else ISSUE_VALIDATOR_MESSAGE
        params = item.get("params")
        if not isinstance(params, _MappingABC):
            params = {}
        return ConfigIssue(code_text, dict(params))
    return ConfigIssue(ISSUE_VALIDATOR_MESSAGE, {"message": _safe_text(item)})


def _normalize_issues(raw: Any) -> List[ConfigIssue]:
    """校验器返回值归一：``None`` / ``True`` 通过，``False`` 一条通用拒绝。"""
    if raw is None or raw is True:
        return []
    if raw is False:
        return [ConfigIssue(ISSUE_VALIDATOR_REJECTED, {"count": 1})]
    if isinstance(raw, (str, bytes, bytearray, _MappingABC, ConfigIssue)):
        return [_as_issue(raw)]
    try:
        items = list(raw)
    except TypeError:
        return [_as_issue(raw)]
    return [_as_issue(item) for item in items]


def _run_validator(validator: Any, candidate: Mapping[Any, Any]) -> List[ConfigIssue]:
    """跑一遍校验器；校验器自己抛异常也算校验失败，旧配置保留。"""
    try:
        raw = validator(candidate)
    except Exception as exc:  # noqa: BLE001 - 校验器异常必须转成结构化错误
        return [ConfigIssue(ISSUE_VALIDATOR_RAISED, {
            "error": "%s: %s" % (type(exc).__name__, exc),
        })]
    return _normalize_issues(raw)


def _coerce_version(value: Any) -> Tuple[Optional[int], Optional[ConfigIssue]]:
    """版本号归一：只接受非负整数，``True`` / ``"3"`` / ``3.0`` 一律拒绝。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None, ConfigIssue(CODE_VERSION_INVALID,
                                 {"value": _safe_text(value)})
    return value, None


@dataclass(frozen=True)
class ConfigSnapshot:
    """一份配置快照：值、版本号、调用方给的 mtime。"""

    values: Mapping[Any, Any] = field(default_factory=dict)
    version: int = 0
    mtime: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        """JSON 友好表示（values 深拷贝）。"""
        return {
            "values": copy.deepcopy(dict(self.values)),
            "version": self.version,
            "mtime": self.mtime,
        }


@dataclass(frozen=True)
class HistoryEntry:
    """一次**已应用**的变更记录；只存摘要与差异，不存运行态引用。"""

    seq: int
    old_version: int
    new_version: int
    old_mtime: Optional[float]
    new_mtime: Optional[float]
    diff: ConfigDiff = field(default_factory=ConfigDiff)

    def copy(self) -> "HistoryEntry":
        """深拷贝差异，避免外部修改内部历史。"""
        return HistoryEntry(self.seq, self.old_version, self.new_version,
                            self.old_mtime, self.new_mtime, self.diff.copy())

    def to_dict(self) -> Dict[str, Any]:
        """JSON 友好表示。"""
        return {
            "seq": self.seq,
            "old_version": self.old_version,
            "new_version": self.new_version,
            "old_mtime": self.old_mtime,
            "new_mtime": self.new_mtime,
            "diff": self.diff.to_dict(),
        }


@dataclass(frozen=True)
class ReloadResult:
    """一次热更新的完整结果——无论成功还是拒绝都返回同一个结构。"""

    applied: bool
    code: str
    old_version: int = 0
    new_version: int = 0
    old_mtime: Optional[float] = None
    new_mtime: Optional[float] = None
    diff: ConfigDiff = field(default_factory=ConfigDiff)
    errors: Tuple[ConfigIssue, ...] = ()
    warnings: Tuple[str, ...] = ()
    seq: int = 0
    history_size: int = 0
    history_dropped: int = 0
    message_key: str = ""
    message_params: Mapping[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """``applied`` 的别名，便于调用方写 ``if result.ok``。"""
        return self.applied

    @property
    def warning_keys(self) -> Tuple[str, ...]:
        """警告码对应的 i18n key，顺序与 ``warnings`` 一致。"""
        return tuple(_MESSAGE_KEYS.get(code, "") for code in self.warnings)

    def to_dict(self) -> Dict[str, Any]:
        """JSON 友好表示；``errors`` 展开为 code/params 列表。"""
        return {
            "applied": self.applied,
            "code": self.code,
            "old_version": self.old_version,
            "new_version": self.new_version,
            "old_mtime": self.old_mtime,
            "new_mtime": self.new_mtime,
            "diff": self.diff.to_dict(),
            "errors": [issue.to_dict() for issue in self.errors],
            "warnings": list(self.warnings),
            "warning_keys": list(self.warning_keys),
            "seq": self.seq,
            "history_size": self.history_size,
            "history_dropped": self.history_dropped,
            "message_key": self.message_key,
            "message_params": dict(self.message_params),
        }


class ConfigHotReloader:
    """持有当前配置，按「读候选 -> 全量校验 -> 原子替换」执行热更新。

    该类**不**读文件、**不**watch mtime、**不**起线程：调用方决定何时把候选与
    mtime 送进来。这样才能在测试里逐条钉死分支，也不会出现「后台线程偷偷换了
    配置」的事故。

    线程安全：所有公开方法共用一把 ``RLock``；``reload`` 在校验期间持锁，
    校验器若回调 ``current`` / ``snapshot`` 不会死锁（可重入）。
    """

    def __init__(self, initial: Any = None, *, version: int = 0,
                 mtime: Optional[float] = None, validator: Any = None,
                 history_limit: int = DEFAULT_HISTORY_LIMIT) -> None:
        if isinstance(history_limit, bool) or not isinstance(history_limit, int) \
                or history_limit < 1:
            raise ValueError("history_limit 必须是 >= 1 的整数")
        if initial is None:
            baseline: Dict[Any, Any] = {}
        elif isinstance(initial, _MappingABC):
            baseline = copy.deepcopy(dict(initial))
        else:
            raise ValueError("initial 必须是映射或 None")
        checked_version, issue = _coerce_version(version)
        if issue is not None:
            raise ValueError("version 必须是 >= 0 的整数")
        self._validator = validator
        self._history_limit = history_limit
        self._history: deque = deque()
        self._lock = threading.RLock()
        self._current = baseline
        self._version = checked_version
        self._mtime = mtime
        self._applied = 0
        self._rejected = 0
        self._unchanged = 0
        self._dropped = 0
        self._seq = 0

    # ── 读 ────────────────────────────────────────────────────
    @property
    def current(self) -> Dict[Any, Any]:
        """当前配置的深拷贝；调用方随便改，不影响内部状态。"""
        with self._lock:
            return copy.deepcopy(self._current)

    def snapshot(self) -> ConfigSnapshot:
        """当前值 + 版本号 + mtime 的不可变快照（值仍是深拷贝）。"""
        with self._lock:
            return ConfigSnapshot(copy.deepcopy(self._current),
                                  self._version, self._mtime)

    def history(self) -> Tuple[HistoryEntry, ...]:
        """已应用变更历史（旧 -> 新），按时间顺序，最多 ``history_limit`` 条。"""
        with self._lock:
            return tuple(entry.copy() for entry in self._history)

    def stats(self) -> Dict[str, Any]:
        """计数快照：应用 / 拒绝 / 未变化 / 历史规模与累计丢弃。"""
        with self._lock:
            return {
                "applied": self._applied,
                "rejected": self._rejected,
                "unchanged": self._unchanged,
                "history_size": len(self._history),
                "history_limit": self._history_limit,
                "history_dropped": self._dropped,
                "version": self._version,
                "mtime": self._mtime,
            }

    # ── 写：三段式 ────────────────────────────────────────────
    def reload(self, candidate: Any, *, version: Any = _UNSET,
               old_mtime: Optional[float] = None,
               new_mtime: Optional[float] = None,
               changed: Optional[bool] = None,
               validator: Any = None) -> ReloadResult:
        """尝试用 ``candidate`` 替换当前配置，返回结构化结果。

        参数
        ----
        candidate : 候选快照；必须是 ``Mapping``，否则 ``config.not_mapping``。
        version   : 显式版本号；不传时优先读 ``candidate["version"]``，再退回
            当前版本。必须是 >= 0 的整数。
        old_mtime : 旧快照的 mtime；缺省用本对象保存的 mtime。
        new_mtime : 新快照的 mtime；应用成功后成为新的当前 mtime。
        changed   : 显式「是否变化」；``False`` 直接按未变化返回，不跑校验。
        validator : 本次专用校验器；缺省用构造时注入的，再缺省用
            :func:`default_validator`。

        判定顺序（固定，写进文档避免调用方猜）：
        变化判定 -> 是否映射 -> 安全冻结（深拷贝探测） -> 版本号合法性 ->
        版本回退 -> 全量校验 -> 原子提交。任一步失败都保留旧配置。
        """
        with self._lock:
            return self._reload_locked(candidate, version, old_mtime,
                                       new_mtime, changed, validator)

    def _reload_locked(self, candidate: Any, version: Any,
                       old_mtime: Optional[float],
                       new_mtime: Optional[float],
                       changed: Optional[bool], validator: Any) -> ReloadResult:
        old_snapshot = copy.deepcopy(self._current)
        old_version = self._version
        old_mtime_eff = self._mtime if old_mtime is None else old_mtime
        is_mapping = isinstance(candidate, _MappingABC)
        diff = _safe_diff(old_snapshot, candidate) if is_mapping else ConfigDiff()

        if not detect_change(old_snapshot, candidate, old_mtime=old_mtime_eff,
                             new_mtime=new_mtime, changed=changed):
            self._unchanged += 1
            return self._build(
                False, CODE_UNCHANGED, diff=diff,
                old_version=old_version, new_version=old_version,
                old_mtime=old_mtime_eff, new_mtime=new_mtime,
                params={"old_mtime": old_mtime_eff, "new_mtime": new_mtime})

        if not is_mapping:
            issue = ConfigIssue(CODE_NOT_MAPPING,
                                {"type_name": type(candidate).__name__})
            return self._reject(CODE_NOT_MAPPING, diff, old_version, old_version,
                                old_mtime_eff, new_mtime, [issue],
                                {"type_name": type(candidate).__name__})

        # 安全冻结：先证明候选可被完整深拷贝，再谈版本与内容校验。这样
        # 「不可复制」始终以 config.copy_failed 结构化返回，不会被后面的
        # diff / 历史记录路径抢先抛出 TypeError。
        try:
            frozen = copy.deepcopy(dict(candidate))
        except Exception as exc:  # noqa: BLE001 - 深拷贝失败必须显式拒绝
            issue = ConfigIssue(CODE_COPY_FAILED, {
                "error": "%s: %s" % (type(exc).__name__, exc)})
            return self._reject(CODE_COPY_FAILED, diff, old_version, old_version,
                                old_mtime_eff, new_mtime, [issue],
                                dict(issue.params))

        new_version, version_issue = self._resolve_version(frozen, version,
                                                           old_version)
        if version_issue is not None:
            return self._reject(CODE_VERSION_INVALID, diff, old_version,
                                old_version, old_mtime_eff, new_mtime,
                                [version_issue],
                                dict(version_issue.params))

        if new_version < old_version:
            issue = ConfigIssue(CODE_VERSION_REGRESSION, {
                "old_version": old_version, "new_version": new_version})
            return self._reject(CODE_VERSION_REGRESSION, diff, old_version,
                                new_version, old_mtime_eff, new_mtime, [issue],
                                {"old_version": old_version,
                                 "new_version": new_version})

        # 校验器看原始候选、提交用冻结副本：校验器即使改写参数，也污染不到
        # 即将入库的 frozen，避免「校验后又被改一笔」的 TOCTOU。
        issues = _run_validator(self._pick_validator(validator), candidate)
        if issues:
            return self._reject(CODE_INVALID, diff, old_version, new_version,
                                old_mtime_eff, new_mtime, issues,
                                {"count": len(issues)})

        return self._commit(frozen, diff, old_version, new_version,
                            old_mtime_eff, new_mtime)

    def _resolve_version(self, candidate: Mapping[Any, Any], version: Any,
                         old_version: int) -> Tuple[int, Optional[ConfigIssue]]:
        if version is _UNSET:
            raw = candidate[VERSION_KEY] if VERSION_KEY in candidate else old_version
        else:
            raw = version
        checked, issue = _coerce_version(raw)
        if issue is not None:
            return old_version, issue
        return checked, None

    def _pick_validator(self, override: Any):
        if override is not None:
            return override
        if self._validator is not None:
            return self._validator
        return default_validator

    def _commit(self, frozen: Dict[Any, Any], diff: ConfigDiff,
                old_version: int, new_version: int,
                old_mtime: Optional[float],
                new_mtime: Optional[float]) -> ReloadResult:
        warnings: List[str] = []
        if new_version == old_version:
            warnings.append(WARNING_VERSION_NOT_ADVANCED)
        evicted = False
        if len(self._history) >= self._history_limit:
            self._history.popleft()
            self._dropped += 1
            evicted = True
        if evicted:
            warnings.append(WARNING_HISTORY_TRUNCATED)
        self._seq += 1
        entry = HistoryEntry(self._seq, old_version, new_version,
                             old_mtime, new_mtime, diff.copy())
        self._current = frozen
        self._version = new_version
        self._mtime = new_mtime if new_mtime is not None else old_mtime
        self._history.append(entry)
        self._applied += 1
        params = {
            "old_version": old_version,
            "new_version": new_version,
            "added": len(diff.added),
            "removed": len(diff.removed),
            "changed": len(diff.changed),
        }
        return self._build(
            True, CODE_APPLIED, diff=diff, old_version=old_version,
            new_version=new_version, old_mtime=old_mtime, new_mtime=new_mtime,
            warnings=warnings, params=params)

    def _reject(self, code: str, diff: ConfigDiff, old_version: int,
                new_version: int, old_mtime: Optional[float],
                new_mtime: Optional[float], issues: List[ConfigIssue],
                params: Mapping[str, Any]) -> ReloadResult:
        self._rejected += 1
        return self._build(
            False, code, diff=diff, old_version=old_version,
            new_version=new_version, old_mtime=old_mtime, new_mtime=new_mtime,
            errors=issues, params=params)

    def _build(self, applied: bool, code: str, *,
               diff: ConfigDiff, old_version: int, new_version: int,
               old_mtime: Optional[float], new_mtime: Optional[float],
               errors: Any = (), warnings: Any = (),
               params: Mapping[str, Any]) -> ReloadResult:
        return ReloadResult(
            applied=applied,
            code=code,
            old_version=old_version,
            new_version=new_version,
            old_mtime=old_mtime,
            new_mtime=new_mtime,
            diff=diff.copy(),
            errors=tuple(errors),
            warnings=tuple(warnings),
            seq=self._seq,
            history_size=len(self._history),
            history_dropped=self._dropped,
            message_key=_MESSAGE_KEYS.get(code, ""),
            message_params=dict(params),
        )


# ═══════════════════════════════════════════════════════
# i18n 词条块（待并入 i18n_data；本轮不改语种文件）
# ═══════════════════════════════════════════════════════
#: 语种集合与 ``xlly_harness.i18n.LANGS`` 完全一致；占位符跨语种一致。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.config_hot_reload.code.applied": {
        "zh": "配置已更新：版本 {old_version} → {new_version}（新增 {added} 项 / 删除 {removed} 项 / 修改 {changed} 项）",
        "en": "Config updated: version {old_version} → {new_version} ({added} added / {removed} removed / {changed} changed)",
        "ja": "設定を更新しました：バージョン {old_version} → {new_version}（追加 {added} / 削除 {removed} / 変更 {changed}）",
        "ko": "설정이 업데이트되었습니다: 버전 {old_version} → {new_version}(추가 {added} / 삭제 {removed} / 변경 {changed})",
        "es": "Configuración actualizada: versión {old_version} → {new_version} ({added} añadidos / {removed} eliminados / {changed} modificados)",
        "fr": "Configuration mise à jour : version {old_version} → {new_version} ({added} ajoutés / {removed} supprimés / {changed} modifiés)",
        "de": "Konfiguration aktualisiert: Version {old_version} → {new_version} ({added} hinzugefügt / {removed} entfernt / {changed} geändert)",
        "ru": "Конфигурация обновлена: версия {old_version} → {new_version} (добавлено {added} / удалено {removed} / изменено {changed})",
        "pt": "Configuração atualizada: versão {old_version} → {new_version} ({added} adicionados / {removed} removidos / {changed} alterados)",
        "zh-TW": "設定已更新：版本 {old_version} → {new_version}（新增 {added} 項 / 刪除 {removed} 項 / 修改 {changed} 項）",
    },
    "core.config_hot_reload.code.unchanged": {
        "zh": "配置文件未变化（mtime {old_mtime} → {new_mtime}），未重新加载",
        "en": "Config file unchanged (mtime {old_mtime} → {new_mtime}); not reloaded",
        "ja": "設定ファイルに変更がありません（mtime {old_mtime} → {new_mtime}）。再読み込みは行いません",
        "ko": "설정 파일이 변경되지 않았습니다(mtime {old_mtime} → {new_mtime}). 다시 로드하지 않습니다",
        "es": "El archivo de configuración no cambió (mtime {old_mtime} → {new_mtime}); no se recargó",
        "fr": "Fichier de configuration inchangé (mtime {old_mtime} → {new_mtime}) ; pas de rechargement",
        "de": "Konfigurationsdatei unverändert (mtime {old_mtime} → {new_mtime}); nicht neu geladen",
        "ru": "Файл конфигурации не изменился (mtime {old_mtime} → {new_mtime}); перезагрузка не выполнялась",
        "pt": "Arquivo de configuração inalterado (mtime {old_mtime} → {new_mtime}); não recarregado",
        "zh-TW": "設定檔未變更（mtime {old_mtime} → {new_mtime}），未重新載入",
    },
    "core.config_hot_reload.code.not_mapping": {
        "zh": "候选配置不是键值映射（实际类型 {type_name}），已保留旧配置",
        "en": "Candidate config is not a mapping (got {type_name}); keeping the old config",
        "ja": "候補の設定がマッピングではありません（実際の型 {type_name}）。旧設定を保持します",
        "ko": "후보 설정이 매핑이 아닙니다(실제 형식 {type_name}). 이전 설정을 유지합니다",
        "es": "La configuración candidata no es un mapa (tipo {type_name}); se conserva la anterior",
        "fr": "La configuration candidate n'est pas un mapping (type {type_name}) ; l'ancienne est conservée",
        "de": "Die Kandidatenkonfiguration ist keine Zuordnung (Typ {type_name}); alte Konfiguration bleibt erhalten",
        "ru": "Кандидат конфигурации не является отображением (тип {type_name}); старая конфигурация сохранена",
        "pt": "A configuração candidata não é um mapa (tipo {type_name}); a anterior foi mantida",
        "zh-TW": "候選設定不是鍵值映射（實際型別 {type_name}），已保留舊設定",
    },
    "core.config_hot_reload.code.invalid": {
        "zh": "候选配置校验未通过（{count} 项错误），已保留旧配置",
        "en": "Candidate config failed validation ({count} error(s)); keeping the old config",
        "ja": "候補の設定が検証に失敗しました（{count} 件）。旧設定を保持します",
        "ko": "후보 설정이 검증을 통과하지 못했습니다(오류 {count}건). 이전 설정을 유지합니다",
        "es": "La configuración candidata no superó la validación ({count} error(es)); se conserva la anterior",
        "fr": "La configuration candidate a échoué à la validation ({count} erreur(s)) ; l'ancienne est conservée",
        "de": "Die Kandidatenkonfiguration hat die Prüfung nicht bestanden ({count} Fehler); alte Konfiguration bleibt erhalten",
        "ru": "Кандидат конфигурации не прошёл проверку (ошибок: {count}); старая конфигурация сохранена",
        "pt": "A configuração candidata falhou na validação ({count} erro(s)); a anterior foi mantida",
        "zh-TW": "候選設定驗證未通過（{count} 項錯誤），已保留舊設定",
    },
    "core.config_hot_reload.code.version_regression": {
        "zh": "候选版本 {new_version} 低于当前版本 {old_version}，拒绝回退",
        "en": "Candidate version {new_version} is lower than current {old_version}; rollback rejected",
        "ja": "候補バージョン {new_version} が現在の {old_version} より古いため、ロールバックを拒否します",
        "ko": "후보 버전 {new_version}이(가) 현재 {old_version}보다 낮아 롤백을 거부합니다",
        "es": "La versión candidata {new_version} es menor que la actual {old_version}; se rechaza la reversión",
        "fr": "La version candidate {new_version} est inférieure à l'actuelle {old_version} ; retour arrière refusé",
        "de": "Kandidatenversion {new_version} ist kleiner als die aktuelle {old_version}; Rückschritt abgelehnt",
        "ru": "Версия кандидата {new_version} ниже текущей {old_version}; откат отклонён",
        "pt": "A versão candidata {new_version} é menor que a atual {old_version}; reversão rejeitada",
        "zh-TW": "候選版本 {new_version} 低於目前版本 {old_version}，拒絕回退",
    },
    "core.config_hot_reload.code.version_invalid": {
        "zh": "候选配置版本号非法：{value}（要求 >= 0 的整数）",
        "en": "Invalid candidate config version: {value} (expected an integer >= 0)",
        "ja": "候補設定のバージョンが不正です：{value}（0 以上の整数が必要）",
        "ko": "후보 설정 버전이 올바르지 않습니다: {value}(0 이상의 정수 필요)",
        "es": "Versión de configuración candidata no válida: {value} (se espera un entero >= 0)",
        "fr": "Version de configuration candidate invalide : {value} (entier >= 0 attendu)",
        "de": "Ungültige Kandidaten-Konfigurationsversion: {value} (ganzzahlig >= 0 erwartet)",
        "ru": "Недопустимая версия конфигурации-кандидата: {value} (требуется целое >= 0)",
        "pt": "Versão de configuração candidata inválida: {value} (esperado inteiro >= 0)",
        "zh-TW": "候選設定版本號非法：{value}（要求 >= 0 的整數）",
    },
    "core.config_hot_reload.code.copy_failed": {
        "zh": "候选配置无法安全复制，已保留旧配置：{error}",
        "en": "Candidate config could not be copied safely; keeping the old config: {error}",
        "ja": "候補設定を安全にコピーできないため、旧設定を保持します：{error}",
        "ko": "후보 설정을 안전하게 복사할 수 없어 이전 설정을 유지합니다: {error}",
        "es": "No se pudo copiar de forma segura la configuración candidata; se conserva la anterior: {error}",
        "fr": "Impossible de copier la configuration candidate en toute sécurité ; l'ancienne est conservée : {error}",
        "de": "Die Kandidatenkonfiguration konnte nicht sicher kopiert werden; alte Konfiguration bleibt: {error}",
        "ru": "Не удалось безопасно скопировать конфигурацию-кандидата; старая сохранена: {error}",
        "pt": "Não foi possível copiar a configuração candidata com segurança; a anterior foi mantida: {error}",
        "zh-TW": "候選設定無法安全複製，已保留舊設定：{error}",
    },
    "core.config_hot_reload.issue.missing_key": {
        "zh": "缺少必填项 {key}",
        "en": "Missing required key {key}",
        "ja": "必須項目 {key} がありません",
        "ko": "필수 항목 {key}이(가) 없습니다",
        "es": "Falta la clave obligatoria {key}",
        "fr": "Clé obligatoire {key} manquante",
        "de": "Pflichtschlüssel {key} fehlt",
        "ru": "Отсутствует обязательный ключ {key}",
        "pt": "Chave obrigatória {key} ausente",
        "zh-TW": "缺少必填項 {key}",
    },
    "core.config_hot_reload.issue.type_mismatch": {
        "zh": "键 {key} 的类型应为 {expected}，实际为 {actual}",
        "en": "Key {key} should have type {expected}, got {actual}",
        "ja": "キー {key} の型は {expected} である必要がありますが、実際は {actual} です",
        "ko": "키 {key}의 형식은 {expected}이어야 하지만 실제는 {actual}입니다",
        "es": "La clave {key} debería ser de tipo {expected}, pero es {actual}",
        "fr": "La clé {key} devrait être de type {expected}, mais est {actual}",
        "de": "Schlüssel {key} sollte den Typ {expected} haben, ist aber {actual}",
        "ru": "Ключ {key} должен иметь тип {expected}, а имеет {actual}",
        "pt": "A chave {key} deveria ser do tipo {expected}, mas é {actual}",
        "zh-TW": "鍵 {key} 的型別應為 {expected}，實際為 {actual}",
    },
    "core.config_hot_reload.issue.unknown_key": {
        "zh": "未知配置项 {key}（当前 schema 不接受）",
        "en": "Unknown config key {key} (not accepted by the current schema)",
        "ja": "不明な設定項目 {key}（現在の schema では許可されていません）",
        "ko": "알 수 없는 설정 항목 {key}(현재 schema에서 허용되지 않음)",
        "es": "Clave de configuración desconocida {key} (no aceptada por el esquema actual)",
        "fr": "Clé de configuration inconnue {key} (non acceptée par le schéma actuel)",
        "de": "Unbekannter Konfigurationsschlüssel {key} (vom aktuellen Schema nicht akzeptiert)",
        "ru": "Неизвестный ключ конфигурации {key} (текущая схема его не принимает)",
        "pt": "Chave de configuração desconhecida {key} (não aceita pelo esquema atual)",
        "zh-TW": "未知設定項 {key}（目前 schema 不接受）",
    },
    "core.config_hot_reload.issue.key_not_string": {
        "zh": "配置键必须是字符串，实际为 {key}",
        "en": "Config keys must be strings, got {key}",
        "ja": "設定キーは文字列である必要がありますが、実際は {key} です",
        "ko": "설정 키는 문자열이어야 하지만 실제는 {key}입니다",
        "es": "Las claves de configuración deben ser cadenas, se obtuvo {key}",
        "fr": "Les clés de configuration doivent être des chaînes, reçu {key}",
        "de": "Konfigurationsschlüssel müssen Zeichenketten sein, erhalten: {key}",
        "ru": "Ключи конфигурации должны быть строками, получено {key}",
        "pt": "As chaves de configuração devem ser strings, recebido {key}",
        "zh-TW": "設定鍵必須是字串，實際為 {key}",
    },
    "core.config_hot_reload.issue.validator_raised": {
        "zh": "校验器抛出异常：{error}",
        "en": "Validator raised an exception: {error}",
        "ja": "検証器が例外を送出しました：{error}",
        "ko": "검증기가 예외를 발생시켰습니다: {error}",
        "es": "El validador lanzó una excepción: {error}",
        "fr": "Le validateur a levé une exception : {error}",
        "de": "Der Validator hat eine Ausnahme ausgelöst: {error}",
        "ru": "Валидатор вызвал исключение: {error}",
        "pt": "O validador lançou uma exceção: {error}",
        "zh-TW": "校驗器拋出例外：{error}",
    },
    "core.config_hot_reload.issue.validator_message": {
        "zh": "校验器报告：{message}",
        "en": "Validator reported: {message}",
        "ja": "検証器の報告：{message}",
        "ko": "검증기 보고: {message}",
        "es": "El validador informó: {message}",
        "fr": "Le validateur a signalé : {message}",
        "de": "Validator meldet: {message}",
        "ru": "Сообщение валидатора: {message}",
        "pt": "O validador informou: {message}",
        "zh-TW": "校驗器報告：{message}",
    },
    "core.config_hot_reload.issue.validator_rejected": {
        "zh": "校验器拒绝了候选配置（{count} 项）",
        "en": "Validator rejected the candidate config ({count} issue(s))",
        "ja": "検証器が候補設定を拒否しました（{count} 件）",
        "ko": "검증기가 후보 설정을 거부했습니다({count}건)",
        "es": "El validador rechazó la configuración candidata ({count} problema(s))",
        "fr": "Le validateur a rejeté la configuration candidate ({count} problème(s))",
        "de": "Der Validator hat die Kandidatenkonfiguration abgelehnt ({count} Problem(e))",
        "ru": "Валидатор отклонил конфигурацию-кандидата (проблем: {count})",
        "pt": "O validador rejeitou a configuração candidata ({count} problema(s))",
        "zh-TW": "校驗器拒絕了候選設定（{count} 項）",
    },
    "core.config_hot_reload.warning.history_truncated": {
        "zh": "变更历史已达上限 {limit} 条，最早的条目已按 FIFO 丢弃（累计丢弃 {dropped} 条）",
        "en": "Change history reached its limit of {limit}; oldest entries were dropped FIFO ({dropped} dropped in total)",
        "ja": "変更履歴が上限 {limit} 件に達したため、古いものから FIFO で破棄しました（累計 {dropped} 件）",
        "ko": "변경 이력이 한도 {limit}건에 도달해 오래된 항목부터 FIFO로 폐기했습니다(누적 {dropped}건)",
        "es": "El historial de cambios alcanzó el límite de {limit}; se descartaron los más antiguos por FIFO ({dropped} en total)",
        "fr": "L'historique a atteint la limite de {limit} ; les plus anciens ont été supprimés en FIFO ({dropped} au total)",
        "de": "Der Änderungsverlauf hat das Limit von {limit} erreicht; die ältesten Einträge wurden FIFO verworfen (insgesamt {dropped})",
        "ru": "История изменений достигла предела {limit}; самые старые записи удалены по FIFO (всего удалено {dropped})",
        "pt": "O histórico de alterações atingiu o limite de {limit}; os mais antigos foram descartados em FIFO ({dropped} no total)",
        "zh-TW": "變更歷史已達上限 {limit} 條，最早的條目已按 FIFO 丟棄（累計丟棄 {dropped} 條）",
    },
    "core.config_hot_reload.warning.version_not_advanced": {
        "zh": "内容已变化但版本号仍为 {version}，建议调用方递增版本号",
        "en": "Content changed but the version is still {version}; the caller should increment it",
        "ja": "内容は変更されましたがバージョンは {version} のままです。呼び出し側で更新してください",
        "ko": "내용이 변경되었지만 버전은 여전히 {version}입니다. 호출자가 버전을 올리는 것이 좋습니다",
        "es": "El contenido cambió pero la versión sigue siendo {version}; se recomienda incrementarla",
        "fr": "Le contenu a changé mais la version reste {version} ; il est conseillé de l'incrémenter",
        "de": "Inhalt geändert, Version ist aber weiterhin {version}; der Aufrufer sollte sie erhöhen",
        "ru": "Содержимое изменилось, но версия осталась {version}; вызывающей стороне стоит её увеличить",
        "pt": "O conteúdo mudou, mas a versão continua {version}; recomenda-se incrementá-la",
        "zh-TW": "內容已變更但版本號仍為 {version}，建議呼叫方遞增版本號",
    },
}
