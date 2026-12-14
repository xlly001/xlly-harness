# -*- coding: utf-8 -*-
"""结构化日志的分级过滤 / 字段规整 / 可插拔脱敏钩子（log_levels）。

定位
----
纯标准库的**库层**：不写盘、不读时钟、不订阅事件总线。调用方把 ``ts`` 传进来，
本模块只负责三件事：① 级别过滤；② 把一条记录规整成可稳定 diff 的单行 JSON；
③ 给字符串叶子挂一个可插拔的脱敏钩子。Windows / Linux / macOS / Termux 共用
同一份代码，模块内没有任何 ``os.name`` / ``sys.platform`` 分支。

七个别名，五种语义
------------------
记录级按数值升序：``TRACE=5 < DEBUG=10 < INFO=20 < WARN=30 < ERROR=40``。
``OFF=100`` 与 ``NOTSET=0`` 是**阈值级**，两者不是同义词，给断言也不该是：

* ``OFF``：全关。100 高于任何记录级，``>=`` 判据下一条也过不去；而且它
  **不继承**父级——父级 WARN、子级 OFF，子级依然一条不出（显式关死优先）。
* ``NOTSET``：继承父级。``resolve_threshold(NOTSET, WARN) == WARN``；没有父级
  时落到 :data:`DEFAULT_THRESHOLD`（INFO）。它既不表示「关」，也不表示「全开」。

过滤为什么用 ``>=``
-------------------
用 ``==`` 的话，「设成 WARN」就只能看到 WARN，ERROR 恰好在最需要它的时候被
吞掉。``>=`` 的语义是「阈值及以上全放行」：``should_log(ERROR, WARN) is True``。

记录形状
--------
固定三字段 ``ts`` / ``level`` / ``msg``，其余 extras **平铺**到顶层：

* ``ts`` 原样透传（不读时钟、不改格式），也不参与脱敏——时间戳被打码会让
  日志无法排序，而它本身不是用户内容；
* ``level`` 归一为 ``"WARN"`` 这类规范名（``warning`` / ``WARNING`` 都收敛）；
* ``msg`` 必须是 ``str``，参与脱敏。

三条硬性质：

1. **保留字段不可覆盖**。extras 里出现 ``ts`` / ``level`` / ``msg`` 直接抛
   :class:`ReservedFieldError`（带 ``.fields`` 全量清单），不静默覆盖——静默
   覆盖会让「日志里的 ts 到底是谁的」永久说不清。
2. **键排序稳定**。:func:`build_record` 按 ``str(key)`` 升序插入，
   :func:`render` 再用 ``json.dumps(sort_keys=True)`` 兜底；同一内容用两种
   插入顺序构造，渲染结果逐字节相同，方便 diff。
3. **深度上限默认 6**。超过上限的**整棵子树**替换为字符串
   ``"<depth-exceeded>"``，父键仍在。不截断成半截 dict/list——半截结构在下游
   反序列化时会被当成「真的只到这里」，比报错更难查。

脱敏钩子
--------
钩子是普通可调用对象，默认 :func:`identity`（逐字节原样返回，不偷偷改内容）。
它只作用于**字符串叶子**（``msg`` 与 extras 内的 str），不改键名、不改数字。
钩子抛异常、或返回非 ``str`` 时：**保留原始值**，并给 :class:`Redactor` 的
``failures`` 加一——脱敏失败不能顺带丢掉整条日志，否则「脱敏把日志吃了」
会成为新的故障源。计数放在显式对象上而不是模块全局变量，避免并行线互相污染。

编码开关
--------
:func:`render` 的 ``ensure_ascii`` 默认 ``False``（中文原样保留）。两种选择的
代价是反向的，docstring 只陈述事实、不替调用方拍板：

* ``ensure_ascii=False``：人眼可读，但某些按 ASCII / GBK 二次编码的老管道会
  崩掉或出现乱码；
* ``ensure_ascii=True``：任何管道都能安全吃下，但人眼看 ``\\u4e2d\\u6587``，
  排查时还得再解一次码。

用户可见文本一律走 i18n key（``core.log_levels.*``），本模块只带 zh/en 最小
回退，保证词条尚未合并时不出现裸 key；正式十语种词条随交付说明给出，**不写进
语种文件**，避免与并行线争抢 ``i18n.py`` / ``i18n_data/*``。
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any, Dict, List, Optional

__all__ = [
    "TRACE", "DEBUG", "INFO", "WARN", "ERROR", "OFF", "NOTSET",
    "LEVELS", "THRESHOLDS", "LEVEL_VALUES", "DEFAULT_THRESHOLD",
    "DEFAULT_MAX_DEPTH", "DEPTH_EXCEEDED", "RESERVED_FIELDS",
    "LogError", "LogLevelError", "ReservedFieldError", "RecordError",
    "Redactor", "identity",
    "parse_level", "level_name", "is_record_level",
    "resolve_threshold", "should_log",
    "build_record", "render", "format_record",
]

#: 记录级（可出现在 ``record["level"]`` 上）的数值。
TRACE = 5
DEBUG = 10
INFO = 20
WARN = 30
ERROR = 40

#: 阈值级：``OFF`` 全关且不继承；``NOTSET`` 继承父级。
OFF = 100
NOTSET = 0

#: 五种记录级，顺序即严重度升序。
LEVELS = ("TRACE", "DEBUG", "INFO", "WARN", "ERROR")

#: 两种阈值级（不是记录级，见模块文档）。
THRESHOLDS = ("OFF", "NOTSET")

#: 七个合法级别名 -> 数值；顺序按语义排列，不依赖字典序。
LEVEL_VALUES = {
    "NOTSET": NOTSET,
    "TRACE": TRACE,
    "DEBUG": DEBUG,
    "INFO": INFO,
    "WARN": WARN,
    "ERROR": ERROR,
    "OFF": OFF,
}

#: ``NOTSET`` 无父级时的落点。
DEFAULT_THRESHOLD = INFO

#: 嵌套深度上限的默认值。
DEFAULT_MAX_DEPTH = 6

#: 超限子树的占位字符串（稳定机器值，不随文案改）。
DEPTH_EXCEEDED = "<depth-exceeded>"

#: 记录顶层不可被 extras 覆盖的字段。
RESERVED_FIELDS = ("ts", "level", "msg")

#: 别名 -> 规范名。只收常见同义写法，未登记的名称一律报错，不猜。
_ALIASES = {
    "TRACE": "TRACE",
    "DEBUG": "DEBUG",
    "INFO": "INFO",
    "INFORMATION": "INFO",
    "WARN": "WARN",
    "WARNING": "WARN",
    "ERROR": "ERROR",
    "ERR": "ERROR",
    "CRITICAL": "ERROR",
    "FATAL": "ERROR",
    "OFF": "OFF",
    "NOTSET": "NOTSET",
    "NOT_SET": "NOTSET",
}

_NAME_BY_VALUE = {value: name for name, value in LEVEL_VALUES.items()}
_RECORD_VALUES = frozenset(LEVEL_VALUES[name] for name in LEVELS)

#: i18n 缺 key 时的最小回退（zh/en）；十语种正式词条见交付说明。
_FALLBACK = {
    "core.log_levels.err.bad_level": {
        "zh": "无法识别的日志级别：{value}",
        "en": "Unrecognized log level: {value}",
    },
    "core.log_levels.err.not_record_level": {
        "zh": "OFF/NOTSET 只能做阈值，不能写进记录：{value}",
        "en": "OFF/NOTSET are thresholds, not record levels: {value}",
    },
    "core.log_levels.err.reserved_field": {
        "zh": "extras 不得覆盖保留字段：{fields}",
        "en": "extras must not override reserved fields: {fields}",
    },
    "core.log_levels.err.msg_not_str": {
        "zh": "msg 必须是字符串，收到 {type}",
        "en": "msg must be a string, got {type}",
    },
    "core.log_levels.err.extras_not_mapping": {
        "zh": "extras 必须是映射，收到 {type}",
        "en": "extras must be a mapping, got {type}",
    },
    "core.log_levels.err.max_depth": {
        "zh": "max_depth 必须是 >=0 的整数，收到 {value}",
        "en": "max_depth must be an integer >= 0, got {value}",
    },
    "core.log_levels.err.duplicate_key": {
        "zh": "extras 键名归一后重复：{key}",
        "en": "duplicate extras key after normalization: {key}",
    },
    "core.log_levels.err.bad_key": {
        "zh": "字段名无法转成字符串：{type}",
        "en": "field name cannot be converted to str: {type}",
    },
    "core.log_levels.err.record_not_mapping": {
        "zh": "record 必须是映射，收到 {type}",
        "en": "record must be a mapping, got {type}",
    },
    "core.log_levels.err.render_failed": {
        "zh": "记录无法序列化为 JSON：{why}",
        "en": "record cannot be serialized to JSON: {why}",
    },
    "core.log_levels.err.hook_not_callable": {
        "zh": "脱敏钩子不可调用：{type}",
        "en": "redaction hook is not callable: {type}",
    },
    "core.log_levels.err.redactor_bad": {
        "zh": "redactor 必须是 Redactor 或可调用对象，收到 {type}",
        "en": "redactor must be a Redactor or a callable, got {type}",
    },
}


def _msg(msg_key: str, **kw: Any) -> str:
    """取 i18n 文案；该 key 未合并时退回本模块 zh/en 最小表。

    第一个形参刻意叫 ``msg_key`` 而不是 ``key``：调用处常带 ``key=`` 占位符
    （重复键报错就是），同名会让 ``**kw`` 与位置参数撞车。
    """
    text = None
    try:
        from ..i18n import t                      # 延迟导入，避免与配置成环
        got = t(msg_key, **kw)
        if got and got != msg_key:
            text = got
    except Exception:                             # noqa: BLE001 - i18n 故障不能拖垮日志
        text = None
    if text is None:
        item = _FALLBACK.get(msg_key) or {}
        text = item.get("zh") or item.get("en") or msg_key
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text


def _brief(value: Any, limit: int = 80) -> str:
    """把任意值压成一段短文本；``repr`` 自己炸了也不能让错误消息炸掉。"""
    try:
        text = repr(value)
    except Exception:                             # noqa: BLE001
        return "<unrepr-able %s>" % type(value).__name__
    if len(text) <= limit:
        return text
    return text[:limit] + "..."


# ── 结构化错误 ────────────────────────────────────────────────

class LogError(ValueError):
    """本模块所有结构化错误的基类（仍可被 ``ValueError`` 兜住）。"""


class LogLevelError(LogError):
    """级别名/数值不合法。``.value`` 保留调用方给的原值，便于定位。"""

    def __init__(self, value: Any, key: str = "core.log_levels.err.bad_level") -> None:
        self.value = value
        super().__init__(_msg(key, value=_brief(value)))


class ReservedFieldError(LogError):
    """extras 试图覆盖 ``ts`` / ``level`` / ``msg``；``.fields`` 是全量冲突清单。"""

    def __init__(self, fields: Any) -> None:
        self.fields = tuple(sorted(set(str(f) for f in fields)))
        super().__init__(_msg("core.log_levels.err.reserved_field",
                              fields=", ".join(self.fields)))


class RecordError(LogError):
    """记录形状/类型不合法（extras 非映射、msg 非 str、无法序列化等）。"""


# ── 级别解析与过滤 ────────────────────────────────────────────

def parse_level(value: Any) -> int:
    """把名称或数值解析成级别数值；非法值抛 :class:`LogLevelError`。

    ``bool`` 被显式拒绝：``True == 1`` 会悄悄落进「非法数值」而不是被当成
    名字，提前拦掉比让调用方拿到 1 更好。字符串大小写不敏感，``-`` 与空格
    归一为 ``_``（``not-set`` -> ``NOTSET``）。
    """
    if isinstance(value, bool):
        raise LogLevelError(value)
    if isinstance(value, int):
        if value in _NAME_BY_VALUE:
            return int(value)
        raise LogLevelError(value)
    if isinstance(value, str):
        key = value.strip().upper().replace("-", "_").replace(" ", "_")
        name = _ALIASES.get(key)
        if name is None:
            raise LogLevelError(value)
        return int(LEVEL_VALUES[name])
    raise LogLevelError(value)


def level_name(value: Any) -> str:
    """级别 -> 规范名（``"WARNING"`` / ``30`` 都归一为 ``"WARN"``）。"""
    return _NAME_BY_VALUE[parse_level(value)]


def is_record_level(value: Any) -> bool:
    """是否是**记录级**（``TRACE``..``ERROR``）；非法名与阈值级都返回 ``False``。

    刻意不抛异常：这个函数用于「能不能写进记录」的分支判断，调用方通常
    只想要一个布尔值；需要错误详情时用 :func:`parse_level`。
    """
    try:
        return parse_level(value) in _RECORD_VALUES
    except LogError:
        return False


def resolve_threshold(level: Any, parent: Any = None) -> int:
    """把阈值解析成生效数值；只有 ``NOTSET`` 会去看 ``parent``。

    * ``OFF`` -> ``OFF``（100），永不继承，子级显式关死优先；
    * ``NOTSET`` -> ``parent`` 的数值；``parent`` 缺省或同为 ``NOTSET`` 时落到
      :data:`DEFAULT_THRESHOLD`（INFO）；
    * 其余按自身数值。

    不实现多级祖先链：``parent`` 在调用方那里已经应当是「父级生效阈值」。
    """
    resolved = parse_level(level)
    if resolved != NOTSET:
        return resolved
    if parent is None:
        return int(DEFAULT_THRESHOLD)
    inherited = parse_level(parent)
    if inherited == NOTSET:
        return int(DEFAULT_THRESHOLD)
    return int(inherited)


def should_log(level: Any, threshold: Any, parent: Any = None) -> bool:
    """``level >= 生效阈值`` 才放行；记录级为 ``OFF``/``NOTSET`` 时恒 ``False``。

    ``>=`` 是刻意的：阈值 WARN 时 ERROR 必须仍然通过。``OFF``/``NOTSET`` 不是
    可发生的记录级，把它们当记录级传入时一律不放行（而不是让 0 混进比较）。
    """
    record_value = parse_level(level)
    if record_value not in _RECORD_VALUES:
        return False
    return record_value >= resolve_threshold(threshold, parent)


# ── 脱敏钩子 ──────────────────────────────────────────────────

def identity(value: str) -> str:
    """默认钩子：原样返回，逐字节不变（不偷偷改内容）。"""
    return value


class Redactor:
    """把可插拔钩子包成带失败计数的对象。

    ``hook`` 默认 :func:`identity`。``apply`` 只在「钩子抛异常」或「钩子返回
    非 str」时累加 ``failures`` 并退回原始值；正常返回不做任何二次加工。
    """

    __slots__ = ("hook", "failures")

    def __init__(self, hook: Optional[Any] = None) -> None:
        if hook is None:
            hook = identity
        if not callable(hook):
            raise LogError(_msg("core.log_levels.err.hook_not_callable",
                                type=type(hook).__name__))
        self.hook = hook
        self.failures = 0

    def apply(self, text: str) -> str:
        """对单个字符串叶子执行钩子；失败降级为原文并计数。"""
        try:
            out = self.hook(text)
        except Exception:                         # noqa: BLE001 - 钩子是用户代码
            self.failures += 1
            return text
        if not isinstance(out, str):
            self.failures += 1
            return text
        return out

    def reset(self) -> None:
        """清零失败计数（复用同一个 Redactor 时由调用方显式决定）。"""
        self.failures = 0


# ── 字段规整 ──────────────────────────────────────────────────

def _key_text(key: Any) -> str:
    """字段名一律转成 ``str``；转换失败抛结构化错误，不丢字段。"""
    if isinstance(key, str):
        return key
    try:
        return str(key)
    except Exception:                             # noqa: BLE001 - 恶意 __str__
        raise RecordError(_msg("core.log_levels.err.bad_key",
                               type=type(key).__name__))


def _finite_float(value: float) -> Any:
    """非有限浮点转成 JSON 合法字面量字符串；有限值原样返回。"""
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "Infinity" if value > 0 else "-Infinity"
    return value


def _sanitize(value: Any, depth: int, redactor: Optional[Redactor],
              max_depth: int) -> Any:
    """把任意值规整成 JSON 安全结构，并在超深处整棵子树替换为占位串。

    ``depth`` 是本值所处的层级：extras 的**值**从 1 开始。先判深度再判类型，
    因此「超限处」无论原本是容器还是标量，都会被同一占位串替代——这样父键
    一定还在，下游看到的是一棵完整但被剪枝的树，而不是半截结构。
    """
    if depth > max_depth:
        return DEPTH_EXCEEDED
    if isinstance(value, str):
        return redactor.apply(value) if redactor is not None else value
    if isinstance(value, Mapping):
        return _normalize_mapping(value, depth, redactor, max_depth)
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, depth + 1, redactor, max_depth) for item in value]
    if isinstance(value, float):
        return _finite_float(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", "backslashreplace")
    return value


def _normalize_mapping(mapping: Mapping, depth: int,
                       redactor: Optional[Redactor],
                       max_depth: int) -> Dict[str, Any]:
    """映射 -> 键全为 str 的普通 dict；归一后撞键抛 ``RecordError``。"""
    out: Dict[str, Any] = {}
    for key, item in mapping.items():
        text_key = _key_text(key)
        if text_key in out:
            raise RecordError(_msg("core.log_levels.err.duplicate_key",
                                   key=text_key))
        out[text_key] = _sanitize(item, depth + 1, redactor, max_depth)
    return out


def _check_max_depth(max_depth: Any) -> int:
    if isinstance(max_depth, bool) or not isinstance(max_depth, int) or max_depth < 0:
        raise RecordError(_msg("core.log_levels.err.max_depth",
                               value=_brief(max_depth)))
    return int(max_depth)


def _prepare_redactor(redactor: Any) -> Redactor:
    """``None`` -> 恒等 Redactor；裸可调用对象自动包装；其余报错。"""
    if redactor is None:
        return Redactor()
    if isinstance(redactor, Redactor):
        return redactor
    if callable(redactor):
        return Redactor(redactor)
    raise LogError(_msg("core.log_levels.err.redactor_bad",
                        type=type(redactor).__name__))


# ── 记录构造与渲染 ────────────────────────────────────────────

def build_record(ts: Any, level: Any, msg: str, extras: Any = None, *,
                 redactor: Optional[Any] = None,
                 max_depth: int = DEFAULT_MAX_DEPTH) -> Dict[str, Any]:
    """构造一条可直接 :func:`render` 的记录（``dict``，键已按字符串排序）。

    参数：
    * ``ts``：调用方给的时间戳，**原样**放进记录（本模块不读时钟、不解析）；
    * ``level``：五种记录级之一，别名会归一；``OFF``/``NOTSET`` 抛
      :class:`LogLevelError`；
    * ``msg``：必须是 ``str``，参与脱敏；
    * ``extras``：可选映射，**平铺**到记录顶层；命中保留字段抛
      :class:`ReservedFieldError`；
    * ``redactor``：:class:`Redactor` 或裸可调用对象；缺省恒等；
    * ``max_depth``：嵌套深度上限，``>=0`` 的整数。

    ``ts`` 不参与脱敏：它是管线元数据，打码后无法排序，也不是用户内容。
    """
    numeric = parse_level(level)
    if numeric not in _RECORD_VALUES:
        raise LogLevelError(level, "core.log_levels.err.not_record_level")
    if not isinstance(msg, str):
        raise RecordError(_msg("core.log_levels.err.msg_not_str",
                               type=type(msg).__name__))
    limit = _check_max_depth(max_depth)
    guard = _prepare_redactor(redactor)

    body: Dict[str, Any] = {
        "ts": ts,
        "level": _NAME_BY_VALUE[numeric],
        "msg": guard.apply(msg),
    }
    if extras is not None:
        if not isinstance(extras, Mapping):
            raise RecordError(_msg("core.log_levels.err.extras_not_mapping",
                                   type=type(extras).__name__))
        raw: Dict[str, Any] = {}
        conflicts: List[str] = []
        for key, item in extras.items():
            text_key = _key_text(key)
            if text_key in RESERVED_FIELDS:
                conflicts.append(text_key)
            if text_key in raw:
                raise RecordError(_msg("core.log_levels.err.duplicate_key",
                                       key=text_key))
            raw[text_key] = item
        if conflicts:
            raise ReservedFieldError(conflicts)
        body.update(_normalize_mapping(raw, 0, guard, limit))
    return {key: body[key] for key in sorted(body)}


def render(record: Any, *, ensure_ascii: bool = False) -> str:
    """渲染为**单行** JSON；键排序稳定，``ensure_ascii`` 默认 ``False``。

    单行由 ``json.dumps`` 保证：``msg`` 里的换行/制表符会被转义成 ``\\n`` /
    ``\\t``，不会把一条日志劈成两行。``ensure_ascii=False`` 让中文原样可读，
    但要求下游管道能按 UTF-8 处理；``True`` 让任何 ASCII 管道都能吃下，代价
    是人眼看到的是 ``\\uXXXX``。
    """
    if not isinstance(record, Mapping):
        raise RecordError(_msg("core.log_levels.err.record_not_mapping",
                               type=type(record).__name__))
    try:
        return json.dumps(dict(record), ensure_ascii=bool(ensure_ascii),
                          sort_keys=True, separators=(",", ":"),
                          allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise RecordError(_msg("core.log_levels.err.render_failed",
                               why="%s: %s" % (type(exc).__name__, exc))) from exc


def format_record(ts: Any, level: Any, msg: str, extras: Any = None, *,
                  redactor: Optional[Any] = None,
                  max_depth: int = DEFAULT_MAX_DEPTH,
                  ensure_ascii: bool = False) -> str:
    """:func:`build_record` + :func:`render` 的一步封装，返回单行 JSON 文本。"""
    record = build_record(ts, level, msg, extras, redactor=redactor,
                          max_depth=max_depth)
    return render(record, ensure_ascii=ensure_ascii)
