# -*- coding: utf-8 -*-
"""``core/config_layers.py`` —— 多层配置合并与来源解释（纯标准库）。

本模块只做一件事：把调用方给的若干份配置合并成一份**有效配置**，并说清
「每个值是哪一层给的、哪些值被压掉了、为什么」。它不管「运行中变更检测与
提交」，那是 ``core/config_hot_reload.py`` 的职责；两者不重叠。

四层固定优先级（低 -> 高）
--------------------------
``DEFAULT`` < ``FILE`` < ``ENV`` < ``CLI``

为什么本模块**不读文件、不读 ``os.environ``**
---------------------------------------------
四层数据全部由调用方以 ``dict`` 传入。理由不是省事，而是可测性：一旦模块
自己读环境变量，测试就从「断言本模块的规则」退化成「断言跑测试那台机器上
恰好有哪些变量」。同一份测试在别人的机器、CI、手机上会得到不同结果，失败
时也分不清是代码坏了还是环境不一样。读文件同理（权限、换行、编码、路径）。
所以本模块是纯函数：同样输入、同样输出，不碰磁盘、不碰进程环境、不产生
日志、不依赖当前语言。

三种「空」必须分开
------------------
==========================  =========================  ==================
输入形态                    有效值                     说明
==========================  =========================  ==================
键不存在                    ``MISSING``                ``get()`` 返回哨兵
键存在、值显式 ``None``     ``None``                  来源照常记录
键存在、值 ``""``/``[]``/``{}``  空串/空容器            默认算有效值
==========================  =========================  ==================

``treat_empty_as_missing`` 默认为 ``False``，且开关本身是三态的：
未传（``None``）= 用默认；传 ``False`` = 显式不启用；传 ``True`` = 启用。
结果里 ``treat_empty_as_missing`` 是生效值，``treat_empty_as_missing_explicit``
区分「未传」与「显式传 ``False``」。两者行为等价是安全的：默认值就是
``False``，且开关只影响「空值算不算候选」，不影响任何其他判定；显式与否只
是给审计留痕。

合并模式必须显式选
------------------
``merge="replace"``（高优先层整值覆盖）与 ``merge="deep"``（``dict`` 递归
合并）必须二选一，没有默认值——默认值会让「我以为在深合并、其实在覆盖」
变成静默事故。``deep`` 下 ``list`` 与 ``tuple`` **整体替换，不拼接**：拼接
会让「删掉一个元素」在配置层无法表达（低优先层的旧元素会永远粘回来）。

类型冲突不静默强转
------------------
高优先层给 ``str``、低优先层给 ``int`` 时，报 ``type_conflict``，**保留双方
原值**（赢家的原值 + 被压的原值），不做 ``str()``/``int()``。

类型族表（本模块的判据就是这张表，不靠 ``isinstance`` 猜）：

============  ==================  ============================  ==========
族            成员                同族时的行为                  跨族
============  ==================  ============================  ==========
``none``      ``NoneType``        特殊：显式清空，不参与冲突    不冲突
``bool``      ``bool``            高优先原值胜出，不转换        冲突
``number``    ``int``、``float``  高优先原值胜出，不转换        冲突
``str``       ``str``             同上                          冲突
``bytes``     ``bytes``           同上                          冲突
``bytearray`` ``bytearray``       同上                          冲突
``list``      ``list``            同上（``deep`` 也不拼接）      冲突
``tuple``     ``tuple``           同上（``deep`` 也不拼接）      冲突
``dict``      ``dict``            高优先原值；``deep`` 递归合并  冲突
``set``       ``set``             高优先原值胜出，不转换        冲突
``frozenset`` ``frozenset``       同上                          冲突
其它          每个具体类型自成一族  同上                          冲突
============  ==================  ============================  ==========

判据说明：

* ``bool`` 与 ``int`` **不同族**——``True == 1`` 是 Python 的坑，必须拦住；
* ``int`` 与 ``float`` **同族**——``timeout: 5`` 改成 ``timeout: 5.0`` 是同一个
  语义字段，判冲突会让用户改一行小数就炸；但同族**不等于转换**：谁在高优先层
  就原样保留谁的 ``type()``（``5`` 仍是 ``int``，``5.0`` 仍是 ``float``），低
  优先原值进 ``shadowed``。**同族也不承诺类型化读取一定成功**：``float`` 胜出
  时 ``get_int()`` 报 ``expected_int``，参数里带实际类型 ``float``，因为把
  ``5.0`` 读成 ``5`` 是类型转换，而本模块不做任何转换——``5.0`` 与 ``5.7`` 在
  ``is_integer()`` 上能分开，但在「是否改写调用方拿到的类型」上分不开，且
  ``float`` 超过 2^53 后无法精确表示整数。需要数值的调用方请 ``get()`` 取回
  原值后按 ``type()`` 自行处理；本模块不提供会做隐式转换的 ``get_float()``；
* ``list`` 与 ``tuple`` **不同族**，``bytes`` 与 ``bytearray`` **也不同族**——
  这两处用的是**同一条原则：可变性优先于表示形态**。``bytearray`` 支持原地
  ``append`` / ``del`` / 切片赋值且不可哈希，``bytes`` 全都不支持且可哈希；
  这与 ``list`` / ``tuple`` 的差别是同一类，不是相近。判据只能是「能否原地
  改、能否做 ``dict`` 键」，不能因为「内容一样」就当成同一族——否则同一类输入
  会在两张表里得到相反结论；
* ``None`` 是「显式清空」的合法值，不与任何类型冲突：它照常胜出，低层值进
  ``shadowed``。

键路径规则
----------
路径分隔符固定为 ``.``。所有层的键视为**扁平路径**（``"server.port"``），
``dict`` 值本身是「一个值」，不是会被展开的子树。

* ``a`` 与 ``a.b`` 同时存在：``a.b`` 更具体，按路径独立解析；``a`` 的整体值
  **不丢弃**，作为 ``relation="ancestor"`` 条目记入 ``a.b`` 的 ``shadowed``。
* ``a`` 是标量（非 ``dict``）而 ``a.b`` 存在：报 ``scalar_as_mapping``，
  不把标量当 ``dict`` 下钻；两个原值都留在结构化结果里。

环境层键名映射
--------------
``env_to_path`` / ``env_layer`` 只接收调用方给的 ``Mapping``，不读真实环境。
规则：``XLLY_FOO_BAR`` -> ``foo.bar``；``__``（双下划线）表示**字面下划线**，
即 ``XLLY_A__B`` -> ``a_b``；统一转小写；前缀可配（默认 ``XLLY_``）；不带
前缀的变量直接忽略（这不是数据错误，环境里本来就有大量无关变量）。

确定性
------
``resolve()`` 的键按字符串排序输出；``shadowed`` 按层优先级从低到高（同层
内按输入顺序）排列；``issues`` 按 ``(path, code)`` 排序。不依赖 ``dict`` /
``set`` 的迭代顺序，因此两种 ``PYTHONHASHSEED`` 下的结果逐字节一致。

国际化
------
本模块不渲染文案，也不在模块级 import ``i18n``（那会把 ``os`` 带进来）。
``I18N_ENTRIES`` 是本模块用到的全部词条，10 个预设语种齐全、占位符跨语种
一致。渲染入口 ``format_message`` 的**第一个形参叫 ``msg_key`` 而不是
``key``**：本项目已两次踩到 ``TypeError: got multiple values for argument
'key'``——调用方把 ``key`` 放进 ``**params`` 时，``t(key, **params)`` 必炸。

规模与平台
----------
纯标准库、零第三方依赖；不做 ``os.name`` / ``sys.platform`` 判断，因此没有
平台分支。本批仅在 Windows 上实跑，Linux/macOS 未运行验证。
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace as _dc_replace
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional, Tuple

__all__ = [
    "Layer", "LAYERS", "MISSING", "is_missing",
    "MERGE_REPLACE", "MERGE_DEEP", "MERGE_MODES",
    "DEFAULT_ENV_PREFIX", "DEFAULT_LANG", "I18N_LANGS", "TYPE_FAMILIES",
    "OUTCOME_WINNER", "OUTCOME_SHADOWED", "OUTCOME_ABSENT",
    "OUTCOME_IGNORED_EMPTY",
    "RELATION_VALUE", "RELATION_ANCESTOR",
    "ERR_TYPE_CONFLICT", "ERR_SCALAR_AS_MAPPING", "ERR_INVALID_LAYER",
    "ERR_INVALID_KEY", "ERR_INVALID_MERGE", "ERR_INVALID_FLAG",
    "ERR_INVALID_ENV_NAME", "ERR_EXPECTED_INT", "ERR_KEY_MISSING",
    "ConfigError", "Shadowed", "ResolvedValue", "Candidate",
    "ConfigIssue", "Explanation", "Resolution",
    "resolve", "env_to_path", "env_layer", "format_message",
    "I18N_ENTRIES",
]


# ── 层：枚举而不是裸字符串 ──────────────────────────────────────
class Layer(str, Enum):
    """配置来源层。继承 ``str`` 便于 JSON / 日志直接序列化。"""

    DEFAULT = "default"
    FILE = "file"
    ENV = "env"
    CLI = "cli"

    def __str__(self) -> str:  # 让日志里显示 "file" 而不是 "Layer.FILE"
        return self.value

    @property
    def rank(self) -> int:
        """优先级序号，越大越优先。"""
        return _LAYER_RANK[self]


_LAYER_RANK: Dict[Layer, int] = {
    Layer.DEFAULT: 0,
    Layer.FILE: 1,
    Layer.ENV: 2,
    Layer.CLI: 3,
}
LAYERS: Tuple[Layer, ...] = (Layer.DEFAULT, Layer.FILE, Layer.ENV, Layer.CLI)


# ── 缺失哨兵：与 None / 空容器严格区分 ─────────────────────────
class _MissingType:
    """``MISSING`` 的类型。不要实例化，直接用模块级 ``MISSING``。"""

    __slots__ = ()

    def __repr__(self) -> str:
        return "MISSING"


MISSING = _MissingType()


def is_missing(value: Any) -> bool:
    """判断是否为缺失哨兵。``None`` / ``""`` / ``[]`` / ``{}`` 都返回 False。"""
    return value is MISSING


# ── 合并模式 ───────────────────────────────────────────────────
MERGE_REPLACE = "replace"
MERGE_DEEP = "deep"
MERGE_MODES: Tuple[str, ...] = (MERGE_REPLACE, MERGE_DEEP)

# ── 环境层 ─────────────────────────────────────────────────────
DEFAULT_ENV_PREFIX = "XLLY_"

# ── 候选结局 / 被压关系：稳定字符串，便于日志与断言 ────────────
OUTCOME_WINNER = "winner"
OUTCOME_SHADOWED = "shadowed"
OUTCOME_ABSENT = "absent"
OUTCOME_IGNORED_EMPTY = "ignored_empty"
OUTCOMES: Tuple[str, ...] = (
    OUTCOME_WINNER, OUTCOME_SHADOWED, OUTCOME_ABSENT, OUTCOME_IGNORED_EMPTY,
)

RELATION_VALUE = "value"
RELATION_ANCESTOR = "ancestor"

# ── 错误码：稳定字符串，不许随手改名（调用方会按它分支）────────
ERR_TYPE_CONFLICT = "type_conflict"
ERR_SCALAR_AS_MAPPING = "scalar_as_mapping"
ERR_INVALID_LAYER = "invalid_layer"
ERR_INVALID_KEY = "invalid_key"
ERR_INVALID_MERGE = "invalid_merge_mode"
ERR_INVALID_FLAG = "invalid_flag"
ERR_INVALID_ENV_NAME = "invalid_env_name"
ERR_EXPECTED_INT = "expected_int"
ERR_KEY_MISSING = "key_missing"

_MESSAGE_KEYS: Dict[str, str] = {
    ERR_TYPE_CONFLICT: "core.config_layers.issue.type_conflict",
    ERR_SCALAR_AS_MAPPING: "core.config_layers.issue.scalar_as_mapping",
    ERR_INVALID_LAYER: "core.config_layers.issue.invalid_layer",
    ERR_INVALID_KEY: "core.config_layers.issue.invalid_key",
    ERR_INVALID_MERGE: "core.config_layers.issue.invalid_merge_mode",
    ERR_INVALID_FLAG: "core.config_layers.issue.invalid_flag",
    ERR_INVALID_ENV_NAME: "core.config_layers.issue.invalid_env_name",
    ERR_EXPECTED_INT: "core.config_layers.issue.expected_int",
    ERR_KEY_MISSING: "core.config_layers.issue.key_missing",
}

DEFAULT_LANG = "zh"
#: 与 ``xlly_harness/i18n.py`` 的 ``LANGS`` 保持同一组代号；此处不 import 它，
#: 因为 ``i18n`` 顶层 import 了 ``os``，会把本模块「不碰进程环境」的边界打破。
I18N_LANGS: Tuple[str, ...] = (
    "zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW",
)

_TYPE_NONE = "none"
_TYPE_TAGS: Dict[type, str] = {
    bool: "bool",
    int: "int",
    float: "float",
    str: "str",
    bytes: "bytes",
    bytearray: "bytearray",
    list: "list",
    tuple: "tuple",
    dict: "dict",
    set: "set",
    frozenset: "frozenset",
}
#: 类型族表：族 -> 具体类型标签。未列出的类型各自成族（用限定类名当族名）。
#: ``bytes`` / ``bytearray`` 与 ``list`` / ``tuple`` 用同一条原则拆族：可变性
#: 优先于表示形态（可原地改 / 不可哈希 vs 不可原地改 / 可哈希）。
TYPE_FAMILIES: Dict[str, Tuple[str, ...]] = {
    "none": ("none",),
    "bool": ("bool",),
    "number": ("int", "float"),
    "str": ("str",),
    "bytes": ("bytes",),
    "bytearray": ("bytearray",),
    "list": ("list",),
    "tuple": ("tuple",),
    "dict": ("dict",),
    "set": ("set",),
    "frozenset": ("frozenset",),
}
_FAMILY_BY_TAG: Dict[str, str] = {
    tag: family
    for family, tags in TYPE_FAMILIES.items()
    for tag in tags
}
#: 会被 ``treat_empty_as_missing`` 视作「空」的容器/字符串类型。
_EMPTY_TYPES = (str, bytes, bytearray, list, tuple, dict, set, frozenset)


# ── 异常：只用于「调用方用错了 API」，数据冲突走结构化结果 ──────
class ConfigError(Exception):
    """配置层 API 误用。

    ``code`` 是稳定字符串（``ERR_*`` 之一）；``message_key`` 指向
    ``I18N_ENTRIES`` 里的词条；``params`` 是词条占位符参数。数据层面的冲突
    （类型不一致、标量下钻）**不抛**本异常，而是进 ``Resolution.issues``，
    这样一次 ``resolve`` 能收集全部问题，而不是撞到第一个就中断。
    """

    def __init__(self, code: str,
                 message_key: str = "",
                 params: Optional[Mapping[str, Any]] = None) -> None:
        self.code = code
        self.message_key = message_key or _MESSAGE_KEYS.get(code, "")
        self.params: Dict[str, Any] = dict(params or {})
        super().__init__(code)

    def __str__(self) -> str:
        if not self.params:
            return self.code
        pairs = ", ".join("%s=%r" % (k, self.params[k])
                          for k in sorted(self.params))
        return "%s (%s)" % (self.code, pairs)


# ── 返回值数据类 ───────────────────────────────────────────────
@dataclass(frozen=True)
class Shadowed:
    """一个被压掉的值。

    ``relation="value"``：同一条路径上被高优先层压掉的值。
    ``relation="ancestor"``：更粗粒度的前缀键（如 ``a`` 对 ``a.b``）的整体值，
    它没有被丢弃，只是让位给更具体的路径；``path`` 指向前缀键。
    """

    layer: Layer
    value: Any
    path: str = ""
    relation: str = RELATION_VALUE


@dataclass(frozen=True)
class ResolvedValue:
    """一条路径的最终结果：值 + 谁赢的 + 谁被压了。"""

    path: str
    value: Any
    source: Layer
    shadowed: Tuple[Shadowed, ...] = ()


@dataclass(frozen=True)
class Candidate:
    """某一层对某条路径的表态，用于 ``explain`` 的完整链路。"""

    layer: Layer
    present: bool
    value: Any = MISSING
    outcome: str = OUTCOME_ABSENT


@dataclass(frozen=True)
class ConfigIssue:
    """一条结构化问题。``params`` 仅由本模块构造，构造后不再修改。"""

    code: str
    path: str
    message_key: str
    params: Mapping[str, Any] = field(default_factory=dict)
    high_layer: Optional[Layer] = None
    high_value: Any = MISSING
    low_layer: Optional[Layer] = None
    low_value: Any = MISSING


@dataclass(frozen=True)
class Explanation:
    """``explain(path)`` 的返回：四层逐层表态 + 最终结果 + 该路径的问题。"""

    path: str
    candidates: Tuple[Candidate, ...]
    resolved: Optional[ResolvedValue]
    issues: Tuple[ConfigIssue, ...]

    @property
    def winner(self) -> Optional[Layer]:
        return self.resolved.source if self.resolved is not None else None


@dataclass(frozen=True)
class Resolution:
    """``resolve()`` 的返回。字段整体只读（``frozen=True``）。"""

    entries: Tuple[ResolvedValue, ...]
    issues: Tuple[ConfigIssue, ...]
    traces: Tuple[Explanation, ...]
    merge: str
    treat_empty_as_missing: bool
    treat_empty_as_missing_explicit: bool

    # ── 只读视图 ──
    @property
    def paths(self) -> Tuple[str, ...]:
        """已解析的路径，按字符串升序。"""
        return tuple(entry.path for entry in self.entries)

    @property
    def values(self) -> Dict[str, ResolvedValue]:
        """路径 -> ``ResolvedValue``，插入顺序即升序。"""
        return {entry.path: entry for entry in self.entries}

    def __len__(self) -> int:
        return len(self.entries)

    def __contains__(self, path: Any) -> bool:
        return any(entry.path == path for entry in self.entries)

    def get(self, path: str, default: Any = MISSING) -> Any:
        """取有效值；路径不存在时返回 ``default``（默认是 ``MISSING``）。"""
        for entry in self.entries:
            if entry.path == path:
                return entry.value
        return default

    def get_int(self, path: str, default: Any = MISSING) -> int:
        """按 ``int`` 读取；``bool`` 与 ``float`` 都被明确拒绝。

        不做转换：``"1"`` 不会变成 ``1``，``True`` 不会变成 ``1``，``5.0`` 也
        不会变成 ``5``——即使 ``5.0.is_integer()`` 为真。``int``/``float`` 在
        合并期同族只表示「不判冲突」，**不表示**类型化读取会成功；``float``
        胜出时这里报 ``expected_int``，``params["actual_type"]`` 写明是
        ``"float"`` 而不是 ``"int"``（10 个语种的文案都带该占位符），调用方
        不必回查四层配置。需要数值请看 :meth:`get` 拿到的原值。
        """
        value = self.get(path, default)
        if is_missing(value):
            raise ConfigError(ERR_KEY_MISSING, params={"path": path})
        if type(value) is bool or type(value) is not int:
            raise ConfigError(ERR_EXPECTED_INT, params={
                "path": path,
                "actual_type": _type_tag(value),
            })
        return value

    def explain(self, path: str) -> Explanation:
        """返回某条路径的完整链路。

        未知路径**不抛异常**：抛异常会把「四层逐一为 ``absent``」这份最有用的
        诊断证据变成一堆栈，调用方（设置诊断面板一类）反而看不出是没配、还是
        配了没赢。因此这里返回四层全 ``absent`` 的链 + ``resolved=None``，
        并额外挂一条 ``key_missing`` issue（只在该 ``Explanation`` 里，不进入
        ``Resolution.issues``——后者只统计真正出现在某层里的路径）。
        """
        for trace in self.traces:
            if trace.path == path:
                return trace
        missing = ConfigIssue(
            code=ERR_KEY_MISSING,
            path=path,
            message_key=_MESSAGE_KEYS[ERR_KEY_MISSING],
            params={"path": path},
        )
        return Explanation(
            path=path,
            candidates=tuple(Candidate(layer, False) for layer in LAYERS),
            resolved=None,
            issues=(missing,),
        )

    def to_dict(self) -> Dict[str, Any]:
        """可 JSON 序列化的稳定快照（键序固定，便于逐字节比对）。"""
        return {
            "entries": {entry.path: _entry_to_dict(entry)
                        for entry in self.entries},
            "issues": [_issue_to_dict(issue) for issue in self.issues],
            "merge": self.merge,
            "treat_empty_as_missing": self.treat_empty_as_missing,
            "treat_empty_as_missing_explicit":
                self.treat_empty_as_missing_explicit,
        }


# ── 小工具 ─────────────────────────────────────────────────────
def _type_tag(value: Any) -> str:
    """具体类型标签。``bool`` 单独成类，绝不与 ``int`` 混同。"""
    if value is None:
        return _TYPE_NONE
    tag = _TYPE_TAGS.get(type(value))
    if tag is not None:
        return tag
    cls = type(value)
    return "%s.%s" % (getattr(cls, "__module__", "?"),
                      getattr(cls, "__qualname__", "?"))


def _type_family(value: Any) -> str:
    """类型族。冲突判定只看族，不看具体标签（见模块 docstring 的族表）。"""
    tag = _type_tag(value)
    return _FAMILY_BY_TAG.get(tag, tag)


def _is_empty_value(value: Any) -> bool:
    """``treat_empty_as_missing`` 认定为空的值。``None`` 不算空（它是显式值）。"""
    if value is None:
        return False
    if isinstance(value, _EMPTY_TYPES):
        return len(value) == 0
    return False


def _sort_shadowed(items: Tuple[Shadowed, ...]) -> Tuple[Shadowed, ...]:
    """按（层优先级，值关系，前缀路径）稳定排序：低优先在前。"""
    return tuple(sorted(
        items,
        key=lambda item: (
            item.layer.rank,
            0 if item.relation == RELATION_VALUE else 1,
            item.path,
        ),
    ))


def _sort_mapping(value: Dict[Any, Any]) -> Dict[Any, Any]:
    """键全是 ``str`` 的 ``dict`` 递归按字典序重建；否则原样返回。"""
    if not all(isinstance(k, str) for k in value):
        return value
    out: Dict[Any, Any] = {}
    for key in sorted(value):
        item = value[key]
        out[key] = _sort_mapping(item) if isinstance(item, dict) else item
    return out


def _deep_merge(base: Dict[Any, Any], override: Dict[Any, Any]) -> Dict[Any, Any]:
    """递归合并两份 ``dict``；``list`` / ``tuple`` 整体替换，不拼接。"""
    out: Dict[Any, Any] = dict(base)
    for key, value in override.items():
        current = out.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            out[key] = _deep_merge(current, value)
        else:
            out[key] = value
    return _sort_mapping(out)


def _entry_to_dict(entry: ResolvedValue) -> Dict[str, Any]:
    return {
        "value": entry.value,
        "source": entry.source.value,
        "shadowed": [
            {
                "layer": item.layer.value,
                "value": item.value,
                "path": item.path,
                "relation": item.relation,
            }
            for item in entry.shadowed
        ],
    }


def _issue_to_dict(issue: ConfigIssue) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "code": issue.code,
        "path": issue.path,
        "message_key": issue.message_key,
        "params": dict(issue.params),
    }
    if issue.high_layer is not None:
        data["high_layer"] = issue.high_layer.value
        data["high_value"] = issue.high_value
    if issue.low_layer is not None:
        data["low_layer"] = issue.low_layer.value
        data["low_value"] = issue.low_value
    return data


def _issue_sort_key(issue: ConfigIssue) -> Tuple[str, str, str]:
    return (
        issue.path,
        issue.code,
        str(issue.params.get("blocking_path", "")),
    )


# ── 入参校验 ───────────────────────────────────────────────────
def _check_merge_mode(merge: Any) -> str:
    if merge not in MERGE_MODES:
        raise ConfigError(ERR_INVALID_MERGE, params={
            "allowed": " / ".join(MERGE_MODES),
            "merge": str(merge),
        })
    return str(merge)


def _check_treat_empty(value: Any) -> Tuple[bool, bool]:
    """返回 ``(生效值, 是否显式传入)``。只接受 ``True`` / ``False`` / ``None``。"""
    if value is None:
        return False, False
    if type(value) is not bool:
        raise ConfigError(ERR_INVALID_FLAG, params={"value": repr(value)})
    return value, True


def _parse_layer(raw: Any) -> Layer:
    if isinstance(raw, Layer):
        return raw
    if isinstance(raw, str):
        try:
            return Layer(raw.strip().lower())
        except ValueError:
            pass
    raise ConfigError(ERR_INVALID_LAYER, params={
        "layer": repr(raw),
        "allowed": ", ".join(layer.value for layer in LAYERS),
    })


def _validate_path(path: Any) -> str:
    if not isinstance(path, str) or not path:
        raise ConfigError(ERR_INVALID_KEY, params={
            "path": repr(path), "reason": "empty",
        })
    parts = path.split(".")
    for part in parts:
        if not part:
            raise ConfigError(ERR_INVALID_KEY, params={
                "path": repr(path), "reason": "empty_segment",
            })
        if part != part.strip():
            raise ConfigError(ERR_INVALID_KEY, params={
                "path": repr(path), "reason": "surrounding_whitespace",
            })
    return path


def _layer_mappings(raw: Any, raw_layer: Any) -> List[Mapping[str, Any]]:
    """把一层的入参归一为「按顺序排列的多份 Mapping」。

    同一层允许给一个 ``Mapping``，或一个 ``list``/``tuple``（同层多份，后者
    覆盖前者，顺序即调用方写的顺序）。``None`` 视为空层。
    """
    if raw is None:
        return []
    if isinstance(raw, Mapping):
        return [raw]
    if isinstance(raw, (list, tuple)):
        out: List[Mapping[str, Any]] = []
        for item in raw:
            if item is None:
                continue
            if not isinstance(item, Mapping):
                raise ConfigError(ERR_INVALID_LAYER, params={
                    "layer": repr(raw_layer),
                    "allowed": "Mapping 或 Mapping 序列",
                })
            out.append(item)
        return out
    raise ConfigError(ERR_INVALID_LAYER, params={
        "layer": repr(raw_layer),
        "allowed": "Mapping 或 Mapping 序列",
    })


def _normalize_layers(layers: Any) -> List[Tuple[Layer, Mapping[str, Any]]]:
    """归一为按优先级升序、同层按输入顺序排列的 ``(layer, mapping)`` 列表。"""
    if layers is None:
        return []
    if not isinstance(layers, Mapping):
        raise ConfigError(ERR_INVALID_LAYER, params={
            "layer": repr(type(layers).__name__),
            "allowed": "Mapping",
        })
    seen: Dict[Layer, Any] = {}
    ordered: List[Tuple[Layer, Mapping[str, Any]]] = []
    for raw_layer, raw_value in layers.items():
        layer = _parse_layer(raw_layer)
        if layer in seen:
            raise ConfigError(ERR_INVALID_LAYER, params={
                "layer": repr(raw_layer),
                "allowed": "每层只允许出现一次（同层多份请用序列）",
            })
        seen[layer] = raw_value
        for mapping in _layer_mappings(raw_value, raw_layer):
            for key in mapping:
                _validate_path(key)
            ordered.append((layer, mapping))
    ordered.sort(key=lambda pair: pair[0].rank)
    return ordered


def _collect_paths(ordered: List[Tuple[Layer, Mapping[str, Any]]]) -> List[str]:
    paths = set()
    for _layer, mapping in ordered:
        paths.update(mapping.keys())
    return sorted(paths)


# ── 解析主逻辑 ─────────────────────────────────────────────────
def _build_chain(path: str,
                 ordered: List[Tuple[Layer, Mapping[str, Any]]],
                 treat_empty_as_missing: bool) -> List[Candidate]:
    """构造逐层链路。

    四层**永远都出现在链路上**（没给的层记缺席），同层多份按输入顺序排列。
    这样 ``explain()`` 才能回答「为什么 FILE 没赢」——没给 FILE 和 FILE 给了
    但被压掉是两件事，不能都表现成「链上没这一项」。
    """
    by_layer: Dict[Layer, List[Mapping[str, Any]]] = {}
    for layer, mapping in ordered:
        by_layer.setdefault(layer, []).append(mapping)

    chain: List[Candidate] = []
    for layer in LAYERS:
        mappings = by_layer.get(layer)
        if not mappings:
            chain.append(Candidate(layer, False, MISSING, OUTCOME_ABSENT))
            continue
        for mapping in mappings:
            if path not in mapping:
                chain.append(Candidate(layer, False, MISSING, OUTCOME_ABSENT))
                continue
            value = mapping[path]
            if treat_empty_as_missing and _is_empty_value(value):
                chain.append(Candidate(
                    layer, True, value, OUTCOME_IGNORED_EMPTY))
            else:
                # 先记 shadowed，赢家稍后改写成 winner。
                chain.append(Candidate(
                    layer, True, value, OUTCOME_SHADOWED))
    return chain


def _resolve_one(path: str,
                 chain: List[Candidate],
                 effective: List[Candidate],
                 merge_mode: str) -> Tuple[Any, Layer, Tuple[Shadowed, ...],
                                           List[Candidate], List[ConfigIssue]]:
    """解析单条路径：赢家、被压值、类型冲突、deep 合并。"""
    winner = effective[-1]
    updated: List[Candidate] = []
    for candidate in chain:
        if candidate is winner:
            updated.append(_dc_replace(candidate, outcome=OUTCOME_WINNER))
        else:
            updated.append(candidate)

    shadowed = tuple(
        Shadowed(candidate.layer, candidate.value) for candidate in effective[:-1]
    )

    issues: List[ConfigIssue] = []
    winner_family = _type_family(winner.value)
    for candidate in effective[:-1]:
        loser_family = _type_family(candidate.value)
        if (loser_family == winner_family or loser_family == _TYPE_NONE
                or winner_family == _TYPE_NONE):
            continue  # 同族合并；None 是显式清空，不与任何类型冲突
        issues.append(ConfigIssue(
            code=ERR_TYPE_CONFLICT,
            path=path,
            message_key=_MESSAGE_KEYS[ERR_TYPE_CONFLICT],
            params={
                "path": path,
                "high_layer": winner.layer.value,
                "high_type": _type_tag(winner.value),
                "low_layer": candidate.layer.value,
                "low_type": _type_tag(candidate.value),
            },
            high_layer=winner.layer,
            high_value=winner.value,
            low_layer=candidate.layer,
            low_value=candidate.value,
        ))

    value = winner.value
    if merge_mode == MERGE_DEEP and all(
            isinstance(candidate.value, dict) for candidate in effective):
        merged: Dict[Any, Any] = {}
        for candidate in effective:
            merged = _deep_merge(merged, candidate.value)
        value = _sort_mapping(merged)
    return value, winner.layer, shadowed, updated, issues


def _longest_prefix(path: str, resolved: Mapping[str, ResolvedValue]) -> Optional[str]:
    """在已解析路径里找最长的严格前缀（按 ``.`` 边界）。"""
    parts = path.split(".")
    for index in range(len(parts) - 1, 0, -1):
        candidate = ".".join(parts[:index])
        if candidate in resolved:
            return candidate
    return None


def _annotate_ancestors(
        paths: List[str],
        resolved: Dict[str, ResolvedValue]) -> List[Tuple[str, ConfigIssue]]:
    """处理 ``a`` 与 ``a.b`` 共存：``a.b`` 更具体；``a`` 的整体值进 shadowed。"""
    found: List[Tuple[str, ConfigIssue]] = []
    for path in paths:
        current = resolved.get(path)
        if current is None:
            continue
        prefix = _longest_prefix(path, resolved)
        if prefix is None:
            continue
        ancestor = resolved[prefix]
        if isinstance(ancestor.value, dict):
            extra = Shadowed(
                layer=ancestor.source,
                value=ancestor.value,
                path=prefix,
                relation=RELATION_ANCESTOR,
            )
            resolved[path] = _dc_replace(
                current, shadowed=_sort_shadowed(current.shadowed + (extra,)))
            continue
        found.append((path, ConfigIssue(
            code=ERR_SCALAR_AS_MAPPING,
            path=path,
            message_key=_MESSAGE_KEYS[ERR_SCALAR_AS_MAPPING],
            params={
                "path": path,
                "blocking_path": prefix,
                "blocking_layer": ancestor.source.value,
                "blocking_type": _type_tag(ancestor.value),
            },
            high_layer=current.source,
            high_value=current.value,
            low_layer=ancestor.source,
            low_value=ancestor.value,
        )))
    return found


def resolve(layers: Any, *,
            merge: str,
            treat_empty_as_missing: Optional[bool] = None) -> Resolution:
    """合并四层配置并解释每个值的来源。

    参数
    ----
    layers : Mapping[Layer | str, Mapping | Sequence[Mapping] | None]
        各层数据。键可以是 ``Layer`` 或 ``"default"/"file"/"env"/"cli"``；
        值可以是单个 ``Mapping``，也可以是同层的多份 ``Mapping`` 序列
        （后者覆盖前者，顺序即调用方书写顺序）。
    merge : ``"replace"`` 或 ``"deep"``
        **必填**，没有默认值。
    treat_empty_as_missing : bool | None
        ``None``（默认）= 用默认 ``False``；``True`` 时把 ``""`` / ``[]`` /
        ``{}`` 等空值当作缺失；``False`` 显式关闭。

    返回
    ----
    ``Resolution``：``entries`` 按路径升序；``issues`` 按 ``(path, code)``
    升序；``traces`` 覆盖所有出现过的路径，供 ``explain()`` 查询。

    本函数不读文件、不读 ``os.environ``、不写状态、不产生 I/O。
    """
    merge_mode = _check_merge_mode(merge)
    empty_flag, empty_explicit = _check_treat_empty(treat_empty_as_missing)
    ordered = _normalize_layers(layers)
    paths = _collect_paths(ordered)

    chains: Dict[str, List[Candidate]] = {}
    resolved: Dict[str, ResolvedValue] = {}
    path_issues: Dict[str, List[ConfigIssue]] = {}

    for path in paths:
        chain = _build_chain(path, ordered, empty_flag)
        chains[path] = chain
        effective = [
            candidate for candidate in chain
            if candidate.present and candidate.outcome != OUTCOME_IGNORED_EMPTY
        ]
        if not effective:
            path_issues[path] = []
            continue
        value, source, shadowed, chain, issues = _resolve_one(
            path, chain, effective, merge_mode)
        chains[path] = chain
        resolved[path] = ResolvedValue(path, value, source, shadowed)
        path_issues[path] = issues

    for path, issue in _annotate_ancestors(paths, resolved):
        path_issues.setdefault(path, []).append(issue)

    for path in paths:
        path_issues[path] = sorted(
            path_issues.get(path, []), key=_issue_sort_key)

    entries = tuple(resolved[path] for path in paths if path in resolved)
    traces = tuple(
        Explanation(
            path=path,
            candidates=tuple(chains[path]),
            resolved=resolved.get(path),
            issues=tuple(path_issues.get(path, [])),
        )
        for path in paths
    )
    all_issues = tuple(
        issue for path in paths for issue in path_issues.get(path, [])
    )
    return Resolution(
        entries=entries,
        issues=all_issues,
        traces=traces,
        merge=merge_mode,
        treat_empty_as_missing=empty_flag,
        treat_empty_as_missing_explicit=empty_explicit,
    )


# ── 环境层键名映射（只处理调用方给的 Mapping）──────────────────
def env_to_path(env_name: str, *, prefix: str = DEFAULT_ENV_PREFIX) -> str:
    """把环境变量名映射为配置路径。

    ``XLLY_FOO_BAR`` -> ``foo.bar``；``XLLY_A__B`` -> ``a_b``（``__`` 表示
    字面下划线）；统一转小写。前缀不匹配、剩余部分为空、出现空路径段都抛
    ``ConfigError(ERR_INVALID_ENV_NAME)``。
    """
    if not isinstance(env_name, str):
        raise ConfigError(ERR_INVALID_ENV_NAME, params={
            "name": repr(env_name), "reason": "not_a_string",
        })
    if not isinstance(prefix, str):
        raise ConfigError(ERR_INVALID_ENV_NAME, params={
            "name": env_name, "reason": "bad_prefix",
        })
    if not env_name.startswith(prefix):
        raise ConfigError(ERR_INVALID_ENV_NAME, params={
            "name": env_name, "reason": "prefix_mismatch",
        })
    rest = env_name[len(prefix):]
    if not rest:
        raise ConfigError(ERR_INVALID_ENV_NAME, params={
            "name": env_name, "reason": "empty_name",
        })
    # 先保住 "__"，再把单下划线换成 "."，最后把占位符换回 "_"。
    mapped = rest.replace("__", "\x00").replace("_", ".").replace("\x00", "_")
    path = mapped.lower()
    parts = path.split(".")
    if any(not part for part in parts):
        raise ConfigError(ERR_INVALID_ENV_NAME, params={
            "name": env_name, "reason": "empty_segment",
        })
    return path


def env_layer(environ: Mapping[str, Any], *,
              prefix: str = DEFAULT_ENV_PREFIX) -> Dict[str, Any]:
    """把一份「类环境变量」的 ``Mapping`` 转成 env 层配置。

    * 不带 ``prefix`` 的键**忽略**（环境里本来就有大量无关变量）；
    * 带前缀但名字畸形（空名、空路径段、映射后重复）抛
      ``ConfigError(ERR_INVALID_ENV_NAME)``；
    * 返回按路径升序的 ``dict``，因此可以直接喂给 ``resolve()``。

    本函数不读 ``os.environ``——传什么由调用方决定，测试才不会变成对当前
    机器的断言。
    """
    if not isinstance(environ, Mapping):
        raise ConfigError(ERR_INVALID_ENV_NAME, params={
            "name": repr(type(environ).__name__), "reason": "not_a_mapping",
        })
    out: Dict[str, str] = {}
    origins: Dict[str, str] = {}
    for name in sorted(environ):
        if not isinstance(name, str):
            raise ConfigError(ERR_INVALID_ENV_NAME, params={
                "name": repr(name), "reason": "not_a_string",
            })
        if not name.startswith(prefix):
            continue
        path = env_to_path(name, prefix=prefix)
        if path in out:
            raise ConfigError(ERR_INVALID_ENV_NAME, params={
                "name": name,
                "reason": "duplicate_of:" + origins[path],
            })
        out[path] = environ[name]
        origins[path] = name
    return {path: out[path] for path in sorted(out)}


# ── 文案渲染入口（形参固定叫 msg_key）─────────────────────────
def format_message(msg_key: str, *, lang: str = DEFAULT_LANG,
                   **params: Any) -> str:
    """按 ``I18N_ENTRIES`` 渲染一条用户可见文案。

    第一个形参故意叫 ``msg_key`` 而不是 ``key``：本项目已两次踩到
    ``TypeError: got multiple values for argument 'key'``。把形参改名后，
    ``key`` 可以安全地作为占位符参数出现在 ``**params`` 里，不会与形参撞名。

    ``msg_key`` 或 ``lang`` 不存在时抛 ``KeyError``（属于调用方编码错误）。
    占位符缺失同样抛 ``KeyError``，不静默留下 ``{xxx}``。
    """
    table = I18N_ENTRIES.get(msg_key)
    if table is None:
        raise KeyError("unknown message key: %r" % (msg_key,))
    template = table.get(lang)
    if template is None:
        raise KeyError("language %r missing for %r" % (lang, msg_key))
    return template.format(**params)


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*.py）──────
#: 本批不改语种文件；下表 key 与 ``ConfigIssue.message_key`` /
#: ``ConfigError.message_key`` 一一对应，10 语种齐全。
#: 占位符集合跨语种一致（测试按集合校验），缺失参数会直接 KeyError。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.config_layers.issue.type_conflict": {
        "zh": "配置键 {path} 在 {high_layer} 层是 {high_type}，与 {low_layer} 层的 {low_type} 冲突；保留 {high_layer} 的原值，不做类型转换",
        "en": "Config key {path} is {high_type} in layer {high_layer}, conflicting with {low_type} in layer {low_layer}; the {high_layer} value is kept unchanged (no coercing)",
        "ja": "設定キー {path} は {high_layer} 層では {high_type} ですが、{low_layer} 層の {low_type} と競合します。{high_layer} の元の値をそのまま保持し、型変換は行いません",
        "ko": "설정 키 {path}는 {high_layer} 계층에서 {high_type}이지만 {low_layer} 계층의 {low_type}와 충돌합니다. {high_layer}의 원래 값을 그대로 유지하며 형 변환을 하지 않습니다",
        "es": "La clave {path} es {high_type} en la capa {high_layer} y entra en conflicto con {low_type} en la capa {low_layer}; se conserva el valor de {high_layer} sin convertirlo",
        "fr": "La clé {path} est de type {high_type} dans la couche {high_layer}, en conflit avec {low_type} dans la couche {low_layer} ; la valeur de {high_layer} est conservée sans conversion",
        "de": "Der Schlüssel {path} ist in Ebene {high_layer} vom Typ {high_type} und kollidiert mit {low_type} in Ebene {low_layer}; der Wert aus {high_layer} bleibt unverändert (keine Umwandlung)",
        "ru": "Ключ {path} имеет тип {high_type} в слое {high_layer} и конфликтует с {low_type} в слое {low_layer}; значение из {high_layer} сохраняется без преобразования",
        "pt": "A chave {path} é {high_type} na camada {high_layer} e entra em conflito com {low_type} na camada {low_layer}; o valor de {high_layer} é mantido sem conversão",
        "zh-TW": "設定鍵 {path} 在 {high_layer} 層是 {high_type}，與 {low_layer} 層的 {low_type} 衝突；保留 {high_layer} 的原值，不做型別轉換",
    },
    "core.config_layers.issue.scalar_as_mapping": {
        "zh": "配置键 {path} 需要按路径下钻，但前缀键 {blocking_path} 在 {blocking_layer} 层是 {blocking_type}，不是对象；双方原值均已保留",
        "en": "Key {path} needs path descent, but its prefix {blocking_path} is {blocking_type} in layer {blocking_layer}, not an object; both original values are preserved",
        "ja": "キー {path} はパスをたどる必要がありますが、前置キー {blocking_path} は {blocking_layer} 層では {blocking_type} であり、オブジェクトではありません。両方の元の値を保持します",
        "ko": "키 {path}는 경로 탐색이 필요하지만 접두 키 {blocking_path}가 {blocking_layer} 계층에서 {blocking_type}이라 객체가 아닙니다. 양쪽 원래 값을 모두 보존합니다",
        "es": "La clave {path} requiere descender por la ruta, pero su prefijo {blocking_path} es {blocking_type} en la capa {blocking_layer}, no un objeto; se conservan ambos valores originales",
        "fr": "La clé {path} nécessite un parcours de chemin, mais son préfixe {blocking_path} est de type {blocking_type} dans la couche {blocking_layer}, pas un objet ; les deux valeurs d'origine sont conservées",
        "de": "Der Schlüssel {path} erfordert einen Pfadabstieg, aber sein Präfix {blocking_path} ist in Ebene {blocking_layer} vom Typ {blocking_type} und kein Objekt; beide Originalwerte bleiben erhalten",
        "ru": "Ключ {path} требует спуска по пути, но его префикс {blocking_path} в слое {blocking_layer} имеет тип {blocking_type}, а не объект; оба исходных значения сохранены",
        "pt": "A chave {path} exige descida pelo caminho, mas seu prefixo {blocking_path} é {blocking_type} na camada {blocking_layer}, não um objeto; ambos os valores originais são preservados",
        "zh-TW": "設定鍵 {path} 需要按路徑下鑽，但前綴鍵 {blocking_path} 在 {blocking_layer} 層是 {blocking_type}，不是物件；雙方原值均已保留",
    },
    "core.config_layers.issue.invalid_layer": {
        "zh": "未知配置层 {layer}；可用层：{allowed}",
        "en": "Unknown config layer {layer}; available layers: {allowed}",
        "ja": "不明な設定層 {layer} です。使用可能な層：{allowed}",
        "ko": "알 수 없는 설정 계층 {layer}입니다. 사용 가능한 계층: {allowed}",
        "es": "Capa de configuración desconocida {layer}; capas disponibles: {allowed}",
        "fr": "Couche de configuration inconnue {layer} ; couches disponibles : {allowed}",
        "de": "Unbekannte Konfigurationsebene {layer}; verfügbare Ebenen: {allowed}",
        "ru": "Неизвестный слой конфигурации {layer}; доступные слои: {allowed}",
        "pt": "Camada de configuração desconhecida {layer}; camadas disponíveis: {allowed}",
        "zh-TW": "未知設定層 {layer}；可用層：{allowed}",
    },
    "core.config_layers.issue.invalid_key": {
        "zh": "非法配置键 {path}：{reason}",
        "en": "Invalid config key {path}: {reason}",
        "ja": "不正な設定キー {path}：{reason}",
        "ko": "잘못된 설정 키 {path}: {reason}",
        "es": "Clave de configuración no válida {path}: {reason}",
        "fr": "Clé de configuration invalide {path} : {reason}",
        "de": "Ungültiger Konfigurationsschlüssel {path}: {reason}",
        "ru": "Недопустимый ключ конфигурации {path}: {reason}",
        "pt": "Chave de configuração inválida {path}: {reason}",
        "zh-TW": "非法設定鍵 {path}：{reason}",
    },
    "core.config_layers.issue.invalid_merge_mode": {
        "zh": "merge 只能是 {allowed} 之一，实际为 {merge}",
        "en": "merge must be one of {allowed}; got {merge}",
        "ja": "merge は {allowed} のいずれかである必要があります。実際は {merge}",
        "ko": "merge는 {allowed} 중 하나여야 합니다. 실제 값: {merge}",
        "es": "merge debe ser uno de {allowed}; se recibió {merge}",
        "fr": "merge doit valoir l'une des valeurs {allowed} ; reçu {merge}",
        "de": "merge muss einer von {allowed} sein; erhalten: {merge}",
        "ru": "merge должен быть одним из {allowed}; получено {merge}",
        "pt": "merge deve ser um de {allowed}; recebido {merge}",
        "zh-TW": "merge 只能是 {allowed} 之一，實際為 {merge}",
    },
    "core.config_layers.issue.invalid_flag": {
        "zh": "treat_empty_as_missing 只接受 True / False / None，实际为 {value}",
        "en": "treat_empty_as_missing accepts only True / False / None; got {value}",
        "ja": "treat_empty_as_missing は True / False / None のみ受け付けます。実際は {value}",
        "ko": "treat_empty_as_missing는 True / False / None만 허용합니다. 실제 값: {value}",
        "es": "treat_empty_as_missing solo acepta True / False / None; se recibió {value}",
        "fr": "treat_empty_as_missing n'accepte que True / False / None ; reçu {value}",
        "de": "treat_empty_as_missing akzeptiert nur True / False / None; erhalten: {value}",
        "ru": "treat_empty_as_missing принимает только True / False / None; получено {value}",
        "pt": "treat_empty_as_missing aceita apenas True / False / None; recebido {value}",
        "zh-TW": "treat_empty_as_missing 只接受 True / False / None，實際為 {value}",
    },
    "core.config_layers.issue.invalid_env_name": {
        "zh": "环境变量 {name} 无法映射为配置路径：{reason}",
        "en": "Environment variable {name} cannot be mapped to a config path: {reason}",
        "ja": "環境変数 {name} を設定パスに変換できません：{reason}",
        "ko": "환경 변수 {name}을(를) 설정 경로로 매핑할 수 없습니다: {reason}",
        "es": "La variable de entorno {name} no puede asignarse a una ruta de configuración: {reason}",
        "fr": "La variable d'environnement {name} ne peut pas être associée à un chemin de configuration : {reason}",
        "de": "Die Umgebungsvariable {name} kann keinem Konfigurationspfad zugeordnet werden: {reason}",
        "ru": "Переменную окружения {name} нельзя сопоставить пути конфигурации: {reason}",
        "pt": "A variável de ambiente {name} não pode ser mapeada para um caminho de configuração: {reason}",
        "zh-TW": "環境變數 {name} 無法映射為設定路徑：{reason}",
    },
    "core.config_layers.issue.expected_int": {
        "zh": "配置键 {path} 需要 int（bool 被明确拒绝），实际为 {actual_type}",
        "en": "Config key {path} requires int (bool is explicitly rejected); got {actual_type}",
        "ja": "設定キー {path} は int が必要です（bool は明確に拒否）。実際は {actual_type}",
        "ko": "설정 키 {path}에는 int가 필요합니다(bool는 명시적으로 거부). 실제 값: {actual_type}",
        "es": "La clave {path} requiere int (bool se rechaza explícitamente); se recibió {actual_type}",
        "fr": "La clé {path} exige un int (bool est explicitement refusé) ; reçu {actual_type}",
        "de": "Der Schlüssel {path} erfordert int (bool wird ausdrücklich abgelehnt); erhalten: {actual_type}",
        "ru": "Ключ {path} требует int (bool явно отклоняется); получено {actual_type}",
        "pt": "A chave {path} exige int (bool é rejeitado explicitamente); recebido {actual_type}",
        "zh-TW": "設定鍵 {path} 需要 int（bool 被明確拒絕），實際為 {actual_type}",
    },
    "core.config_layers.issue.key_missing": {
        "zh": "配置键 {path} 不存在",
        "en": "Config key {path} does not exist",
        "ja": "設定キー {path} は存在しません",
        "ko": "설정 키 {path}가 존재하지 않습니다",
        "es": "La clave de configuración {path} no existe",
        "fr": "La clé de configuration {path} n'existe pas",
        "de": "Der Konfigurationsschlüssel {path} existiert nicht",
        "ru": "Ключ конфигурации {path} отсутствует",
        "pt": "A chave de configuração {path} não existe",
        "zh-TW": "設定鍵 {path} 不存在",
    },
}
