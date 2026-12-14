# -*- coding: utf-8 -*-
"""协同失败时的诚实三态：``FULL_COOP`` / ``DEGRADED_LOCAL`` / ``FAILED``（2026-11-10）。

为什么要有这个模块
------------------
分布式 Agent 最容易撒的谎不是「报错」，而是把「没连上别的设备」写成「已完成」。
本模块的唯一职责，就是把一次执行的「协同程度」按**显式证据**翻成三句话之一：

  ``FULL_COOP``       真的协同了：**应走的协同路径全部**有远端完成记录；
  ``DEGRADED_LOCAL``  没有全部协同成功，但本机能接着跑：必须给用户可读的说明；
                      「1 条完成 + 2 条不可达」就落在这里，``completed_remotely``
                      如实记 1，``notice`` 里能读到「三件里成了一件」；
  ``FAILED``          没有全部协同成功，本机也做不了：不能假装「稍后就好」。

三条纪律（都落成不变量，不靠注释约束）
--------------------------------------
1. **状态只由证据推出**：``CoordinationEvidence`` 是调用方给的观测快照
   （每条路径的可达性 + 已完成的路径 + 本机能否单跑 + 观测时刻），
   本模块**不看异常、不读时钟、不发网络请求**。``derive_state()`` 里没有
   ``try/except``：「连不上」是数据（``unreachable``），不是异常；
   代码出错才抛异常（``InconsistentEvidence`` / ``IncompleteEvidence``）。
2. **``FULL_COOP`` 必须是「应走的全做完」**：判据不是「完成过一条」，而是
   ``required_paths`` 里每一条都有远端完成记录。1 条完成 + 2 条不可达只能判
   ``DEGRADED_LOCAL``，``degraded_stages`` 只列未完成的 2 条，``completed_remotely``
   如实记 1——把三分之一说成「完全协同」正是本模块要防的谎。
   反过来，``FULL_COOP``、应走路径非空且 ``completed_remotely == 0``，或「完成数
   + 降级环节数 ≠ 应走路径数」，构造 ``DegradationResult`` 时直接抛
   ``ImplementationError``。
   这条是对外的硬承诺，不是注释里的提醒。``required_paths == ()`` 是空真：
   ``FULL_COOP`` 但 ``is_empty=True``、``completed_remotely == 0``，文案明说
   「本次无需协同」，不得读成「发生过远端协同」。
3. **降级必须说清楚**：``DEGRADED_LOCAL`` 的 ``notice`` 必须同时包含
   「没（全部）协同成功」与「在哪些环节降级」（``degraded_stages`` 非空 tuple）；
   一条都没完成时说「本次没有协同成功」，部分完成时说「只完成了 X/Y」，
   两种话术不能混用。``degraded_stages == ()`` 等于什么都没说，按实现错误处理。
   文案与状态是**唯一绑定**（``NOTICE_BINDINGS`` / ``_notice_key``）：
   ``degraded`` = 零完成，``partial`` = 部分完成，``failed`` = 未完成且本机也
   做不了；三句都带数字，调用方不能自选文案。能力损失清单同理：``None`` 表示
   「没计算」，与空 tuple「计算了、没有损失」是两件事，前者是 bug，后者只允许
   出现在 ``FULL_COOP``。

证据模型
--------
三条协同路径（``COOP_PATHS``，顺序固定，断言与文案都按这个顺序）：

  ``dispatch``  任务转派：把活交给别的设备；
  ``approval``  远端审批：让别的设备上的审批人拍板；
  ``resume``    跨设备续跑：在另一台设备上接着跑同一会话。

``required_paths`` 是「这次应走哪些协同路径」：**keyword-only 必填、没有缺省
值**。它是「本次世界长什么样」的事实，不是偏好——若默认成三条，只走两条且都
成功的任务会被计数守恒不变量挤出 ``degraded_local``（不变量成立，但校验的是
错的东西）。漏传 → Python 原生 ``TypeError``；``None`` → ``IncompleteEvidence``；
``()`` → 合法，表示本次无需协同（``FULL_COOP`` 空真 + ``is_empty``）。声明后
必须去重、属于 ``COOP_PATHS``；``completed_paths`` 必须是它的子集——完成了没
要求走的路径属于证据自相矛盾。

每条路径的状态只有 ``reachable`` / ``unreachable`` / ``unknown`` 三种；**没给的
路径按 ``unknown`` 处理**（没探测 ≠ 不可达 ≠ 可达），在 ``unknown`` 上声称已完成直接拒绝。

``path_status=None`` 与 ``{}`` 是**两件事**：前者=没给任何路径证据，``derive_state``
抛 ``IncompleteEvidence``；后者=显式空表「没有一条被标为不可达」=应走路径都可达
（强结论）。前者必须拒绝，后者才允许判定——「没有证据」不能顺着默认值滑进 ``FULL_COOP``。

``local_can_run=None`` 表示没计算本机能否单跑：此时既不能断言能跑（``DEGRADED_LOCAL``）
也不能断言不能跑（``FAILED``），抛 ``IncompleteEvidence``。**不许猜。**

可逆性
------
``DegradedMode`` 是持有三态的小状态机，只开两条合法迁移：

    DEGRADED_LOCAL --recover()--> FULL_COOP
    FAILED         --reset()----> DEGRADED_LOCAL   （之后才能 recover）

任何跨态跳转抛 ``InvalidTransition``，消息里必须带「当前态 → 目标态」，
``from_state`` / ``to_state`` 也作为属性暴露，便于上层记日志。

时间处理
--------
本模块**不 import ``time`` / ``os`` / 任何网络模块**：时间由调用方传入
（``observed_at`` / ``now`` / ``max_age_s``）。证据过期只追加提示、**不改变状态**；
时钟回拨按「无法证明新鲜」处理（``age_s=0.0``、``stale=True``）。

**消费方契约（反向那条）**：``DegradationResult.is_stale`` 是只读属性；拿结果做
调度、续跑或对外宣称「已协同」之前必须显式读它——``stale=True`` 的 ``FULL_COOP``
只说明「当时成功过」，不是「现在仍可协同」的保证。代码无法强制，故写成契约并用
测试钉住：属性可读、过期结果的 ``notice`` 必带过期提示。

边界
----
纯标准库；不做平台分支；不写文件、不读配置。文案集中在尾部 ``I18N_ENTRIES``
（10 语种，占位符跨语种一致），``format_message`` 首参叫 ``msg_key`` 不叫 ``key``
（本项目已两次踩到 ``TypeError: got multiple values for argument 'key'``）。
本批只新建本文件与其测试；仅 Windows 实跑，Linux / macOS / Android 未验证。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Tuple

__all__ = [
    "STATE_FULL_COOP", "STATE_DEGRADED_LOCAL", "STATE_FAILED", "STATES",
    "PATH_DISPATCH", "PATH_APPROVAL", "PATH_RESUME", "COOP_PATHS",
    "PATH_REACHABLE", "PATH_UNREACHABLE", "PATH_UNKNOWN", "PATH_STATUSES",
    "REASON_PATH_UNREACHABLE", "REASON_PATH_UNKNOWN", "REASON_NOT_COMPLETED",
    "REASON_LOCAL_UNAVAILABLE", "REASON_CODES",
    "CAPABILITY_REMOTE_DISPATCH", "CAPABILITY_REMOTE_APPROVAL",
    "CAPABILITY_CROSS_DEVICE_RESUME", "CAPABILITY_LOCAL_RUN",
    "DEFAULT_LANG", "SUPPORTED_LANGS",
    "KEY_NOTICE_FULL_COOP", "KEY_NOTICE_NO_PATHS", "KEY_NOTICE_DEGRADED",
    "KEY_NOTICE_FAILED", "KEY_NOTICE_PARTIAL", "KEY_NOTICE_STAGES",
    "KEY_NOTICE_STALE", "KEY_LOSS_LINE", "KEY_LIST_SEPARATOR",
    "NOTICE_BINDINGS",
    "CoordinationEvidence", "CapabilityLoss", "DegradationResult",
    "DegradedMode", "DegradedModeError", "InvalidTransition",
    "IncompleteEvidence", "InconsistentEvidence", "ImplementationError",
    "derive_state", "format_message", "I18N_ENTRIES",
]

# ── 三态 ──────────────────────────────────────────────────────
#: 真的协同了：``required_paths`` 里每一条都有远端完成记录（不是「完成过一条」）。
STATE_FULL_COOP = "full_coop"
#: 没有全部协同成功（也可能一条都没成），降级成本机接着跑。
STATE_DEGRADED_LOCAL = "degraded_local"
#: 没有全部协同成功，本机也做不了。
STATE_FAILED = "failed"

#: 全部合法状态，顺序固定（断言、展示都按它）。
STATES: Tuple[str, ...] = (STATE_FULL_COOP, STATE_DEGRADED_LOCAL, STATE_FAILED)

# ── 三条协同路径 ──────────────────────────────────────────────
PATH_DISPATCH = "dispatch"
PATH_APPROVAL = "approval"
PATH_RESUME = "resume"

#: 固定顺序：能力损失清单、降级环节、文案拼接全部按它排，保证可复现。
COOP_PATHS: Tuple[str, ...] = (PATH_DISPATCH, PATH_APPROVAL, PATH_RESUME)

#: 路径的三种观测状态；缺省（没给）= unknown，不是 unreachable。
PATH_REACHABLE = "reachable"
PATH_UNREACHABLE = "unreachable"
PATH_UNKNOWN = "unknown"
PATH_STATUSES: Tuple[str, ...] = (PATH_REACHABLE, PATH_UNREACHABLE, PATH_UNKNOWN)

# ── 原因码（稳定机器码，不是待翻译句子）────────────────────────
REASON_PATH_UNREACHABLE = "path_unreachable"
REASON_PATH_UNKNOWN = "path_unknown"
REASON_NOT_COMPLETED = "not_completed"
REASON_LOCAL_UNAVAILABLE = "local_unavailable"
REASON_CODES: Tuple[str, ...] = (
    REASON_PATH_UNREACHABLE, REASON_PATH_UNKNOWN,
    REASON_NOT_COMPLETED, REASON_LOCAL_UNAVAILABLE)

# ── 能力名（能力损失清单的条目名）──────────────────────────────
CAPABILITY_REMOTE_DISPATCH = "remote_dispatch"
CAPABILITY_REMOTE_APPROVAL = "remote_approval"
CAPABILITY_CROSS_DEVICE_RESUME = "cross_device_resume"
CAPABILITY_LOCAL_RUN = "local_single_run"

#: 路径 -> 失去的能力。固定映射，避免文案与清单各写一份走偏。
_PATH_CAPABILITY: Dict[str, str] = {
    PATH_DISPATCH: CAPABILITY_REMOTE_DISPATCH,
    PATH_APPROVAL: CAPABILITY_REMOTE_APPROVAL,
    PATH_RESUME: CAPABILITY_CROSS_DEVICE_RESUME,
}

#: 路径状态 -> 原因码；``reachable`` 但未完成归 ``not_completed``。
_PATH_REASON: Dict[str, str] = {
    PATH_UNREACHABLE: REASON_PATH_UNREACHABLE,
    PATH_UNKNOWN: REASON_PATH_UNKNOWN,
}

# ── 文案 key ──────────────────────────────────────────────────
_KEY_STATE_PREFIX = "core.degraded_mode.state."
_KEY_PATH_PREFIX = "core.degraded_mode.path."
_KEY_CAPABILITY_PREFIX = "core.degraded_mode.capability."
_KEY_REASON_PREFIX = "core.degraded_mode.reason."

KEY_NOTICE_FULL_COOP = "core.degraded_mode.notice.full_coop"
KEY_NOTICE_NO_PATHS = "core.degraded_mode.notice.no_paths"
KEY_NOTICE_DEGRADED = "core.degraded_mode.notice.degraded"
KEY_NOTICE_FAILED = "core.degraded_mode.notice.failed"
KEY_NOTICE_PARTIAL = "core.degraded_mode.notice.partial"
KEY_NOTICE_STAGES = "core.degraded_mode.notice.stages"
KEY_NOTICE_STALE = "core.degraded_mode.notice.stale"
KEY_LOSS_LINE = "core.degraded_mode.loss.line"
KEY_LIST_SEPARATOR = "core.degraded_mode.list_separator"

#: notice 与状态的唯一绑定表：``(msg_key, 适用条件)``。
#: 条件由 :func:`_notice_key` 实现——调用方只能读 ``notice``，不能自选文案。
#: 三句降级话术的边界：``degraded`` = 一条都没成，``partial`` = 成了但没成完，
#: ``failed`` = 没成完且本机也做不了；三者都带数字，避免「未全部成功」被读成程度差异。
NOTICE_BINDINGS: Tuple[Tuple[str, str], ...] = (
    (KEY_NOTICE_NO_PATHS, "full_coop 且 required_paths=()（本次无需协同，空真）"),
    (KEY_NOTICE_FULL_COOP, "full_coop 且 completed_remotely=len(required_paths)>0"),
    (KEY_NOTICE_DEGRADED, "degraded_local 且 completed_remotely=0"),
    (KEY_NOTICE_PARTIAL, "degraded_local 且 0<completed_remotely<len(required_paths)"),
    (KEY_NOTICE_FAILED, "failed（不论 completed_remotely 是多少）"),
)

#: 默认语种（与 ``capability_matrix`` 一致，便于中文界面直接取用）。
DEFAULT_LANG = "zh"

#: 预设 10 语种；测试按这个集合逐条校验，缺一个即红。
SUPPORTED_LANGS: Tuple[str, ...] = (
    "zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")


# ── 异常族 ────────────────────────────────────────────────────

class DegradedModeError(Exception):
    """本模块所有错误的基类，便于调用方一次性接住。"""


class InvalidTransition(DegradedModeError):
    """非法状态迁移：消息里带「当前态 → 目标态」。

    ``from_state`` / ``to_state`` 同时作为属性暴露：上层写日志、拼告警时
    不必再从自然语言里抠状态名。
    """

    def __init__(self, from_state: str, to_state: str, hint: str = "") -> None:
        self.from_state = from_state
        self.to_state = to_state
        detail = "非法状态迁移：%s → %s" % (from_state, to_state)
        if hint:
            detail += "（%s）" % hint
        super().__init__(detail)


class IncompleteEvidence(DegradedModeError):
    """证据缺字段：调用方没计算就交上来（``local_can_run`` / ``observed_at``）。

    与「证据显示失败」是两回事：前者是没算，后者是算了、结论不好。
    """


class InconsistentEvidence(DegradedModeError):
    """证据自相矛盾：未知路径名、坏状态串、在不可达路径上声称已完成。

    这类输入如果被悄悄接受，最终就会产出「没连上也说完成」的结论，
    因此一律当场拒绝，不做宽容归一。
    """


class ImplementationError(DegradedModeError):
    """模块自身的不变量被破坏：空降级清单、``None`` 损失清单、FULL_COOP 零完成。

    这些组合在派生路径上不可能出现；一旦出现，说明有人绕过 ``derive_state``
    直接构造结果对象，或在派生逻辑里写漏了分支。按实现错误处理，不降级兜底。
    """


# ── 文案渲染 ──────────────────────────────────────────────────

def format_message(msg_key: str, *, lang: str = DEFAULT_LANG, **params: Any) -> str:
    """按 ``I18N_ENTRIES`` 渲染一条用户可见文案。

    第一个形参故意叫 ``msg_key`` 而不是 ``key``：本项目已两次踩到
    ``TypeError: got multiple values for argument 'key'``。改名之后，``key``
    可以安全地作为占位符参数出现在 ``**params`` 里。

    ``msg_key`` 不存在或该语种缺词条时抛 ``KeyError``：这是编码错误，
    不能静默退回裸 key——界面出现 ``core.degraded_mode.notice.degraded``
    等于没有说明。占位符缺失同样由 ``str.format`` 抛 ``KeyError``。
    """
    table = I18N_ENTRIES.get(msg_key)
    if table is None:
        raise KeyError("unknown message key: %r" % (msg_key,))
    template = table.get(lang)
    if template is None:
        raise KeyError("language %r missing for %r" % (lang, msg_key))
    return template.format(**params)


def _join(items: Tuple[str, ...], lang: str) -> str:
    """按语种连接符拼接清单；空清单返回空串。"""
    return format_message(KEY_LIST_SEPARATOR, lang=lang).join(items)


def _stage_label(path: str, lang: str) -> str:
    """协同路径的界面名称（降级环节清单用）。"""
    return format_message(_KEY_PATH_PREFIX + path, lang=lang)


def _capability_label(capability: str, lang: str) -> str:
    """能力名的人话。"""
    return format_message(_KEY_CAPABILITY_PREFIX + capability, lang=lang)


def _reason_label(reason_code: str, lang: str) -> str:
    """原因码的人话。"""
    return format_message(_KEY_REASON_PREFIX + reason_code, lang=lang)


def _loss_text(loss: "CapabilityLoss", lang: str) -> str:
    """一条能力损失的展示串：``能力（原因）``。"""
    return format_message(
        KEY_LOSS_LINE, lang=lang,
        capability=_capability_label(loss.capability, lang),
        reason=_reason_label(loss.reason_code, lang))


# ── 输入归一（严格：宁可当场报错，不做宽容猜测）──────────────────

def _as_status_map(raw: Any) -> Optional[Dict[str, str]]:
    """路径状态映射，保留「没给证据」与「显式空表」的区别。

    ``None`` 原样返回 ``None``：调用方没给任何路径证据，派生时必须拒绝；
    ``{}`` 是显式空表 = 一条都不可达都没有 = 三条都可达（强结论）；
    其余映射逐项校验，未知路径名 / 未知状态串一律 ``InconsistentEvidence``。

    不做「忽略不认识的键」的宽容处理：路径名写错一个字母，忽略之后那条
    路径会静默变成 ``unknown``，最后「三条路径全没连上」可能被读成
    「有一条没探测」，状态就偏了。
    """
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise InconsistentEvidence(
            "path_status 必须是映射或 None，收到 %r" % (type(raw).__name__,))
    out: Dict[str, str] = {}
    for name, status in raw.items():
        path = str(name)
        if path not in COOP_PATHS:
            raise InconsistentEvidence(
                "未知协同路径 %r（可选：%s）"
                % (path, ", ".join(COOP_PATHS)))
        text = str(status).strip().lower() if status is not None else ""
        if text not in PATH_STATUSES:
            raise InconsistentEvidence(
                "路径 %r 的状态 %r 不合法（可选：%s）"
                % (path, status, ", ".join(PATH_STATUSES)))
        out[path] = text
    if not out:
        # 显式空表：调用方明确声明「没有任何一条路径不可达」。
        return {path: PATH_REACHABLE for path in COOP_PATHS}
    return out


def _as_completed_paths(raw: Any) -> Tuple[str, ...]:
    """已完成路径：校验名字、去重、按 ``COOP_PATHS`` 固定顺序输出。

    去重而不是报错：同一路径被报两次仍是「完成了一条」，计数不能翻倍；
    但顺序必须稳定，否则同一证据两次派生会给出不同排列。
    """
    if raw is None:
        return ()
    if isinstance(raw, str):
        items: Tuple[Any, ...] = (raw,)
    elif isinstance(raw, (list, tuple, set, frozenset)):
        items = tuple(raw)
    else:
        raise InconsistentEvidence(
            "completed_paths 必须是序列，收到 %r" % (type(raw).__name__,))
    seen = set()
    for one in items:
        path = str(one or "").strip()
        if path not in COOP_PATHS:
            raise InconsistentEvidence(
                "未知协同路径 %r（可选：%s）"
                % (path, ", ".join(COOP_PATHS)))
        seen.add(path)
    return tuple(path for path in COOP_PATHS if path in seen)


def _as_required_paths(raw: Any) -> Tuple[str, ...]:
    """应走路径：去重、必须属于 ``COOP_PATHS``，按固定顺序输出。

    ``None`` 与 ``()`` 是两件事：

      ``None``  没告诉我这次应走哪些 → 缺证据，抛 ``IncompleteEvidence``；
                「没传参数」由 Python 在调用处抛 ``TypeError``，与此处区分。
      ``()``    明确告诉我「本次无需协同」→ 合法，派生结论是空真的
                ``FULL_COOP``（``is_empty=True``），不是「三条全走」。

    **没有缺省值**：``required_paths`` 描述的是「本次世界长什么样」，是事实
    不是偏好。若默认成三条，只走两条且都成功的任务会被计数守恒不变量挤出
    ``degraded_local``——不变量仍然成立，但校验的是错的东西。
    """
    if raw is None:
        raise IncompleteEvidence(
            "required_paths 不能是 None：没有说明这次应走哪些协同路径"
            "（「没传参数」是 TypeError，与本条区分）")
    if isinstance(raw, str):
        items: Tuple[Any, ...] = (raw,)
    elif isinstance(raw, (list, tuple, set, frozenset)):
        items = tuple(raw)
    else:
        raise InconsistentEvidence(
            "required_paths 必须是序列，收到 %r" % (type(raw).__name__,))
    seen = set()
    for one in items:
        path = str(one or "").strip()
        if path not in COOP_PATHS:
            raise InconsistentEvidence(
                "required_paths 含未知路径 %r（可选：%s）"
                % (path, ", ".join(COOP_PATHS)))
        seen.add(path)
    if not seen:
        # 显式空序列：本次无需协同，是合法输入（空真），不是缺证据。
        return ()
    return tuple(path for path in COOP_PATHS if path in seen)


def _as_opt_local(raw: Any) -> Optional[bool]:
    """``local_can_run`` 只认 ``True`` / ``False`` / ``None``。

    不接受 ``1`` / ``"yes"``：这是「本机能不能单跑」的硬事实，
    宽容转换会把「调用方写了字符串」这种 bug 伪装成有效证据。
    """
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    raise InconsistentEvidence(
        "local_can_run 必须是 True / False / None，收到 %r" % (raw,))


def _as_opt_seconds(raw: Any, field_name: str) -> Optional[float]:
    """可选时间戳：有限浮点或 None；NaN / inf / 布尔 / 字符串一律拒绝。"""
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise IncompleteEvidence("%s 不能是布尔值" % (field_name,))
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise IncompleteEvidence(
            "%s 必须是数字或 None，收到 %r" % (field_name, raw))
    if value != value or value in (float("inf"), float("-inf")):
        raise IncompleteEvidence("%s 必须是有限数字，收到 %r" % (field_name, raw))
    return value


# ── 证据与结果 ────────────────────────────────────────────────

@dataclass(frozen=True)
class CapabilityLoss:
    """降级后不可用的一项能力 + 原因码。

    ``path`` 是它对应的协同路径；``local_single_run`` 这条损失不对应任何
    路径，``path`` 为 ``None``。
    """

    capability: str
    reason_code: str
    path: Optional[str] = None

    def __post_init__(self) -> None:
        capability = str(self.capability or "").strip()
        if not capability:
            raise ImplementationError("能力损失的能力名不能为空")
        reason = str(self.reason_code or "").strip()
        if reason not in REASON_CODES:
            raise ImplementationError(
                "未知原因码 %r（可选：%s）" % (reason, ", ".join(REASON_CODES)))
        path = None if self.path is None else str(self.path).strip()
        if path is not None and path not in COOP_PATHS:
            raise ImplementationError("能力损失引用了未知路径 %r" % (path,))
        object.__setattr__(self, "capability", capability)
        object.__setattr__(self, "reason_code", reason)
        object.__setattr__(self, "path", path)


@dataclass(frozen=True, init=False)
class CoordinationEvidence:
    """一次协同尝试的观测快照（不可变值对象，调用方构造）。

    字段都是「观测到的事实」，不是「推断的结论」：

      ``required_paths``   **必填 keyword-only**：这次应走的协同路径，描述
                           「本次世界长什么样」，模块猜不出来，因此没有缺省值。
                           漏传 → Python 原生 ``TypeError``；``None`` → 缺证据
                           ``IncompleteEvidence``；``()`` → 合法，表示「本次无需
                           协同」，派生为 ``FULL_COOP`` 且 ``is_empty=True``；
      ``path_status``      路径 -> ``reachable`` / ``unreachable`` / ``unknown``；
                           ``None`` = 没给任何路径证据（派生时拒绝）；``{}`` =
                           显式「没有一条不可达」= 应走路径都可达；没给的单条
                           路径按 ``unknown`` 处理（没探测 ≠ 不可达）；
      ``completed_paths``  真的完成过远端工作的路径；必须是 ``required_paths``
                           的子集且都是 ``reachable``，否则证据自相矛盾；
      ``local_can_run``    本机能否单跑；``None`` = 没计算，派生时拒绝；
      ``observed_at``      观测时刻（调用方时钟，秒）；``None`` = 没记。

    为什么不用 dataclass 缺省值实现「必填」：项目声明 ``requires-python>=3.9``，
    ``field(kw_only=True)`` 是 3.10 才有的；这里用 ``init=False`` + 手写带 ``*``
    的 ``__init__``，在 3.9 上同样得到「keyword-only + 漏传原生 TypeError」。
    """

    required_paths: Tuple[str, ...]
    path_status: Optional[Mapping[str, str]] = None
    completed_paths: Tuple[str, ...] = ()
    local_can_run: Optional[bool] = None
    observed_at: Optional[float] = None

    def __init__(self, *, required_paths: Tuple[str, ...],
                 path_status: Optional[Mapping[str, str]] = None,
                 completed_paths: Tuple[str, ...] = (),
                 local_can_run: Optional[bool] = None,
                 observed_at: Optional[float] = None) -> None:
        object.__setattr__(self, "required_paths", required_paths)
        object.__setattr__(self, "path_status", path_status)
        object.__setattr__(self, "completed_paths", completed_paths)
        object.__setattr__(self, "local_can_run", local_can_run)
        object.__setattr__(self, "observed_at", observed_at)
        self.__post_init__()

    def __post_init__(self) -> None:
        status = _as_status_map(self.path_status)
        completed = _as_completed_paths(self.completed_paths)
        required = _as_required_paths(self.required_paths)
        local = _as_opt_local(self.local_can_run)
        observed = _as_opt_seconds(self.observed_at, "observed_at")
        # 完成记录必须同时满足两件事：属于应走路径、且该路径可达。
        # unknown 同样不许声称完成——「不知道通不通」和「确实在远端跑完了」
        # 不能同时成立。
        for path in completed:
            if path not in required:
                raise InconsistentEvidence(
                    "路径 %r 被标记为已完成，但不在 required_paths 里"
                    "（完成了没要求走的路径属于证据自相矛盾）" % (path,))
            if status is None:
                raise IncompleteEvidence(
                    "路径 %r 声称完成，但没有任何 path_status 证据" % (path,))
            state = status.get(path, PATH_UNKNOWN)
            if state != PATH_REACHABLE:
                raise InconsistentEvidence(
                    "路径 %r 被标记为已完成，但其状态是 %r"
                    "（只允许在 reachable 上声称完成）" % (path, state))
        object.__setattr__(self, "path_status", status)
        object.__setattr__(self, "completed_paths", completed)
        object.__setattr__(self, "required_paths", required)
        object.__setattr__(self, "local_can_run", local)
        object.__setattr__(self, "observed_at", observed)

    def status_for(self, path: str) -> str:
        """取某条路径的状态；没给过的单条按 ``unknown``（不是「不可达」）。

        整张表都没给（``path_status is None``）时抛 ``IncompleteEvidence``：
        这不是「全 unknown」，而是「没有证据」，不许在派生里被当成默认值。
        """
        if path not in COOP_PATHS:
            raise InconsistentEvidence(
                "未知协同路径 %r（可选：%s）" % (path, ", ".join(COOP_PATHS)))
        if self.path_status is None:
            raise IncompleteEvidence(
                "path_status 为 None：没有任何路径证据，无法给出 %r 的状态" % (path,))
        return self.path_status.get(path, PATH_UNKNOWN)

    def unfinished_paths(self) -> Tuple[str, ...]:
        """应走但没有任何远端完成记录的路径（按固定顺序）；降级环节的来源。"""
        return tuple(path for path in self.required_paths
                     if path not in self.completed_paths)


@dataclass(frozen=True, init=False)
class DegradationResult:
    """一次「协同程度」的完整结论：状态 + 用户可见说明 + 两份清单。

    ``required_paths`` 与证据一样是**必填 keyword-only**：结论里的「应走
    路径数」必须来自同一份事实，不能由结果对象自己默认成三条。``()`` 合法，
    此时 ``FULL_COOP`` 是**空真**——没有应走的协同路径，不代表发生过远端
    工作；用 :attr:`is_empty` 区分这种情况，别把它读成「协同成功」。

    ``__post_init__`` 把纪律落成不变量，任何一条不满足都抛
    ``ImplementationError``：

      · ``capability_losses is None``  → 没计算，不能当「没有损失」；
      · ``FULL_COOP`` 且应走路径非空、``completed_remotely == 0`` → 自相矛盾；
      · ``FULL_COOP`` 却带降级环节或能力损失 → 自相矛盾；
      · 完成数 + 降级环节数 ≠ 应走路径数 → 计数对不上；
      · 完成数 > 应走路径数 → 不可能；
      · 非 ``FULL_COOP`` 却已完成全部应走路径 → 应判 ``FULL_COOP``；
      · 非 ``FULL_COOP`` 且 ``degraded_stages == ()`` → 等于什么都没说；
      · 非 ``FULL_COOP`` 且能力损失为空 → 降级却没有任何能力不可用，说明没算；
      · ``notice`` 空白 → 用户看不到任何说明。

    ``is_stale`` / ``is_empty`` 是给消费方的只读契约位：拿结果做调度决策前
    必须显式检查 ``is_stale``；看到 ``is_empty`` 时不得宣称「已协同」。
    """

    status: str
    notice: str
    required_paths: Tuple[str, ...]
    degraded_stages: Tuple[str, ...] = ()
    capability_losses: Optional[Tuple[CapabilityLoss, ...]] = ()
    completed_remotely: int = 0
    local_can_run: Optional[bool] = None
    observed_at: Optional[float] = None
    age_s: Optional[float] = None
    stale: bool = False

    def __init__(self, *, status: str, notice: str,
                 required_paths: Tuple[str, ...],
                 degraded_stages: Tuple[str, ...] = (),
                 capability_losses: Optional[Tuple[CapabilityLoss, ...]] = (),
                 completed_remotely: int = 0,
                 local_can_run: Optional[bool] = None,
                 observed_at: Optional[float] = None,
                 age_s: Optional[float] = None,
                 stale: bool = False) -> None:
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "notice", notice)
        object.__setattr__(self, "required_paths", required_paths)
        object.__setattr__(self, "degraded_stages", degraded_stages)
        object.__setattr__(self, "capability_losses", capability_losses)
        object.__setattr__(self, "completed_remotely", completed_remotely)
        object.__setattr__(self, "local_can_run", local_can_run)
        object.__setattr__(self, "observed_at", observed_at)
        object.__setattr__(self, "age_s", age_s)
        object.__setattr__(self, "stale", stale)
        self.__post_init__()

    def __post_init__(self) -> None:
        if self.status not in STATES:
            raise ImplementationError(
                "未知状态 %r（可选：%s）" % (self.status, ", ".join(STATES)))
        if self.capability_losses is None:
            raise ImplementationError(
                "capability_losses 为 None：清单未计算，不能当作「没有损失」")
        losses = tuple(self.capability_losses)
        for item in losses:
            if not isinstance(item, CapabilityLoss):
                raise ImplementationError(
                    "capability_losses 的元素必须是 CapabilityLoss，收到 %r"
                    % (type(item).__name__,))
        required = tuple(self.required_paths)
        # ``()`` 合法：本次无需协同。此时 FULL_COOP 为空真，见 ``is_empty``。
        if len(set(required)) != len(required):
            raise ImplementationError(
                "required_paths 有重复项：%r" % (required,))
        for path in required:
            if path not in COOP_PATHS:
                raise ImplementationError(
                    "required_paths 含未知路径 %r" % (path,))
        stages = tuple(self.degraded_stages)
        if len(set(stages)) != len(stages):
            raise ImplementationError("degraded_stages 有重复项：%r" % (stages,))
        for path in stages:
            if path not in required:
                raise ImplementationError(
                    "degraded_stages 含不在 required_paths 里的路径 %r" % (path,))
        if isinstance(self.completed_remotely, bool) or \
                not isinstance(self.completed_remotely, int):
            raise ImplementationError(
                "completed_remotely 必须是整数，收到 %r"
                % (type(self.completed_remotely).__name__,))
        if self.completed_remotely < 0:
            raise ImplementationError("completed_remotely 不能为负")
        if self.completed_remotely > len(required):
            raise ImplementationError(
                "completed_remotely=%d 超过应走路径数 %d"
                % (self.completed_remotely, len(required)))
        if len(stages) + self.completed_remotely != len(required):
            raise ImplementationError(
                "完成数 %d + 降级环节数 %d ≠ 应走路径数 %d：计数对不上"
                % (self.completed_remotely, len(stages), len(required)))
        if not str(self.notice or "").strip():
            raise ImplementationError("notice 为空：降级说明不能是空串")

        if self.status == STATE_FULL_COOP:
            if self.completed_remotely == 0 and required:
                raise ImplementationError(
                    "FULL_COOP 与 completed_remotely == 0 是自相矛盾的组合："
                    "有应走路径却没完成任何远端工作，不能算协同成功")
            if stages:
                raise ImplementationError(
                    "FULL_COOP 不应带降级环节，收到 %r" % (stages,))
            if losses:
                raise ImplementationError(
                    "FULL_COOP 的能力损失清单必须是空 tuple，收到 %r"
                    % (len(losses),))
        else:
            if self.completed_remotely >= len(required):
                raise ImplementationError(
                    "%s 却完成了全部 %d 条应走路径：应判 FULL_COOP"
                    % (self.status, len(required)))
            if not stages:
                raise ImplementationError(
                    "%s 且 degraded_stages == ()：空清单等于什么都没说"
                    % (self.status,))
            if not losses:
                raise ImplementationError(
                    "%s 的能力损失清单不能为空：降级却没有任何能力不可用"
                    % (self.status,))

        if self.stale and self.age_s is None:
            raise ImplementationError("stale=True 但 age_s 为 None：没有年龄就谈不上过期")
        object.__setattr__(self, "degraded_stages", stages)
        object.__setattr__(self, "capability_losses", losses)
        object.__setattr__(self, "required_paths", required)
        if self.local_can_run is not None:
            object.__setattr__(
                self, "local_can_run", _as_opt_local(self.local_can_run))

    @property
    def is_stale(self) -> bool:
        """证据是否过期（只读契约位，等价于 ``stale``）。

        消费方契约：把结果用于调度、续跑或对外宣称「已协同」之前**必须**读它。
        ``True`` 时 ``FULL_COOP`` 只代表「当时成功过」，不代表现在仍可协同；
        应重新探测后再做决定。
        """
        return self.stale

    @property
    def is_empty(self) -> bool:
        """本次是否无需协同（``required_paths == ()``，只读契约位）。

        ``True`` 时 ``status == FULL_COOP`` 是**空真**：没有应走的协同路径，
        所以「全部完成」成立，但 ``completed_remotely`` 必为 0。消费方不得据此
        宣称「发生了远端协同」，只能宣称「本次无需协同」。
        """
        return not self.required_paths


# ── 派生 ──────────────────────────────────────────────────────

def _derive_losses(evidence: CoordinationEvidence, local_can_run: bool,
                   required_paths: Tuple[str, ...]) -> Tuple[CapabilityLoss, ...]:
    """按证据列「降级后哪些能力不可用」，每条带原因码。

    只列**应走但未完成**的路径：没要求走的路径不算损失，否则会把
    「这次本来就不需要远端审批」误报成「远端审批被降级」。
    顺序固定：``FAILED`` 时先列「本机单跑」这条根因能力，再按
    ``required_paths`` 顺序列协同能力；``DEGRADED_LOCAL`` 只列协同能力。
    """
    out = []
    if local_can_run is False:
        out.append(CapabilityLoss(
            CAPABILITY_LOCAL_RUN, REASON_LOCAL_UNAVAILABLE, path=None))
    for path in required_paths:
        if path in evidence.completed_paths:
            continue
        state = evidence.status_for(path)
        reason = _PATH_REASON.get(state, REASON_NOT_COMPLETED)
        out.append(CapabilityLoss(_PATH_CAPABILITY[path], reason, path=path))
    return tuple(out)


def _notice_key(status: str, completed: int, required_count: int) -> str:
    """状态 + 计数 → notice key 的唯一绑定（表见 ``NOTICE_BINDINGS``）。

    调用方不能自选文案：同一组 ``(status, completed, required_count)``
    永远得到同一个 key，改文案也只能改词条，不能改变绑定。
    """
    if status == STATE_FULL_COOP:
        return KEY_NOTICE_NO_PATHS if required_count == 0 else KEY_NOTICE_FULL_COOP
    if status == STATE_FAILED:
        return KEY_NOTICE_FAILED
    return KEY_NOTICE_PARTIAL if completed > 0 else KEY_NOTICE_DEGRADED


def derive_state(evidence: CoordinationEvidence, *, lang: str = DEFAULT_LANG,
                 now: Optional[float] = None,
                 max_age_s: Optional[float] = None) -> DegradationResult:
    """由显式证据推出三态，并生成用户可见说明。

    判定顺序（写死，不允许调用方猜）：

      1. ``path_status is None`` → 抛 ``IncompleteEvidence``（没有任何路径证据）；
      2. ``required_paths`` 里每一条都有完成记录 → ``FULL_COOP``；
         ``required_paths == ()`` 也落在本条（空真），但 ``is_empty=True``、
         ``completed_remotely == 0``，``notice`` 明确说「本次无需协同」；
      3. 否则 ``local_can_run is False`` → ``FAILED``（本机也做不了）；
      4. 否则 → ``DEGRADED_LOCAL``（没全部协同成功，本机接着跑）。

    第 2 条看的是「应走的路径是否全部完成」，不是「有没有完成过一条」：
    1 条完成 + 2 条不可达落在第 4 条，``completed_remotely`` 如实记 1，
    ``notice`` 里能读到「1/3」，不会把部分成功说成完全协同。

    ``notice`` 与 ``(status, completed, required_count)`` 的唯一绑定见
    :func:`_notice_key` / ``NOTICE_BINDINGS``：``degraded`` 只在零完成时出现，
    ``partial`` 只在部分完成时出现，``failed`` 不论完成几条都用「只完成了 X/Y」
    的措辞——三者都带数字，不允许调用方自由挑文案。

    ``now`` / ``max_age_s`` 只在调用方显式给出时参与新鲜度判断：
    证据过期只往 ``notice`` 追加一条提示，**不改变状态**——状态描述的是
    观测当时的事实，过期描述的是「这条事实有多旧」，两件事分开记。
    给了 ``now`` 但证据没有 ``observed_at``、或给了 ``max_age_s`` 却没有
    ``now``，都属于证据没算完，抛 ``IncompleteEvidence``。
    """
    if not isinstance(evidence, CoordinationEvidence):
        raise TypeError(
            "evidence 必须是 CoordinationEvidence，收到 %r"
            % (type(evidence).__name__,))
    if evidence.path_status is None:
        raise IncompleteEvidence(
            "path_status 为 None：没有提供任何路径证据，"
            "无法区分「没连上」与「没探测」，不能推出三态")
    local = evidence.local_can_run
    if local is None:
        raise IncompleteEvidence(
            "local_can_run 未提供：无法判定本机能否单跑，"
            "不能猜成可用或不可用（DEGRADED_LOCAL 与 FAILED 的差别就在这一项）")
    if max_age_s is not None and now is None:
        raise IncompleteEvidence("给了 max_age_s 却没有给 now：无法计算证据年龄")

    # ── 新鲜度（只影响提示，不影响状态）──
    age_s: Optional[float] = None
    stale = False
    if now is not None:
        now_s = _as_opt_seconds(now, "now")
        if now_s is None:
            raise IncompleteEvidence("now 必须是数字")
        if evidence.observed_at is None:
            raise IncompleteEvidence(
                "给了 now 但证据没有 observed_at：无法证明这条证据是何时观测的")
        raw_age = now_s - evidence.observed_at
        if raw_age < 0:
            # 时钟回拨：无法证明新鲜，按「过期」处理，年龄记 0 不记负数。
            age_s = 0.0
            stale = True
        else:
            age_s = raw_age
            if max_age_s is not None:
                stale = raw_age > float(max_age_s)

    required = evidence.required_paths
    completed = len(evidence.completed_paths)
    unfinished = evidence.unfinished_paths()
    if not unfinished:
        # 应走的全部完成（含「本次无需协同」的空真），才算真的协同成功。
        status = STATE_FULL_COOP
        stages: Tuple[str, ...] = ()
        losses: Tuple[CapabilityLoss, ...] = ()
    else:
        status = STATE_FAILED if local is False else STATE_DEGRADED_LOCAL
        stages = unfinished
        losses = _derive_losses(evidence, local, required)

    # 文案由状态和计数唯一决定：degraded=零完成、partial=部分完成、
    # failed=未完成且本机也做不了；三者都带数字。
    head = format_message(
        _notice_key(status, completed, len(required)), lang=lang,
        completed=completed, required=len(required))
    if stages:
        notice = " ".join((
            head,
            format_message(
                KEY_NOTICE_STAGES, lang=lang,
                stages=_join(tuple(_stage_label(p, lang) for p in stages), lang),
                losses=_join(tuple(_loss_text(l, lang) for l in losses), lang)),
        ))
    else:
        notice = head

    if stale and age_s is not None:
        notice = notice + " " + format_message(
            KEY_NOTICE_STALE, lang=lang, age="%.1f" % (age_s,))

    return DegradationResult(
        status=status, notice=notice, degraded_stages=stages,
        capability_losses=losses, required_paths=required,
        completed_remotely=completed,
        local_can_run=local, observed_at=evidence.observed_at,
        age_s=age_s, stale=stale)


# ── 可逆性（只开两条迁移）─────────────────────────────────────

class DegradedMode:
    """持有三态的小状态机：``recover()`` 与 ``reset()`` 之外没有第三条路。

    合法迁移只有两条：

        DEGRADED_LOCAL --recover()--> FULL_COOP
        FAILED         --reset()----> DEGRADED_LOCAL

    其余一律 ``InvalidTransition``。``FAILED`` 必须显式 ``reset()`` 的原因：
    失败态恢复需要重新评估本机条件，不能靠一次 ``recover()`` 跳过这一步，
    否则「本机也做不了」会被人为抹平成「已完成」。
    """

    def __init__(self, state: str = STATE_DEGRADED_LOCAL) -> None:
        if state not in STATES:
            raise ValueError(
                "未知状态 %r（可选：%s）" % (state, ", ".join(STATES)))
        self._state = state

    @classmethod
    def from_result(cls, result: DegradationResult) -> "DegradedMode":
        """按一次派生结果初始化状态机（结果对象自带不变量校验）。"""
        if not isinstance(result, DegradationResult):
            raise TypeError(
                "result 必须是 DegradationResult，收到 %r"
                % (type(result).__name__,))
        return cls(result.status)

    @property
    def state(self) -> str:
        """当前状态（只读；改状态只能走 ``recover`` / ``reset``）。"""
        return self._state

    def recover(self) -> str:
        """``DEGRADED_LOCAL`` → ``FULL_COOP``；其余源状态一律拒绝。"""
        if self._state != STATE_DEGRADED_LOCAL:
            hint = ("FAILED 必须先 reset()" if self._state == STATE_FAILED else "")
            raise InvalidTransition(self._state, STATE_FULL_COOP, hint)
        self._state = STATE_FULL_COOP
        return self._state

    def reset(self) -> str:
        """``FAILED`` → ``DEGRADED_LOCAL``；这是从失败态出来的唯一入口。"""
        if self._state != STATE_FAILED:
            raise InvalidTransition(self._state, STATE_DEGRADED_LOCAL)
        self._state = STATE_DEGRADED_LOCAL
        return self._state


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*）─────────
#: 本批不改任何语种文件；下表 10 预设语种齐全，占位符集合跨语种一致
#: （测试按 ``string.Formatter`` 校验）。``{completed}`` / ``{stages}`` /
#: ``{losses}`` / ``{age}`` / ``{capability}`` / ``{reason}`` / ``{required}``
#: 七种占位符在所有语种里必须同名同数出现。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.degraded_mode.state.full_coop": {
        "zh": "完全协同",
        "en": "Full cooperation",
        "ja": "完全協調",
        "ko": "완전 협업",
        "es": "Cooperación completa",
        "fr": "Coopération complète",
        "de": "Volle Kooperation",
        "ru": "Полная кооперация",
        "pt": "Cooperação completa",
        "zh-TW": "完全協同",
    },
    "core.degraded_mode.state.degraded_local": {
        "zh": "降级本机单跑",
        "en": "Degraded to a local-only run",
        "ja": "ローカル単独実行へ降格",
        "ko": "로컬 단독 실행으로 강등",
        "es": "Degradado a ejecución local",
        "fr": "Dégradé en exécution locale",
        "de": "Auf lokalen Lauf reduziert",
        "ru": "Понижено до локального запуска",
        "pt": "Degradado para execução local",
        "zh-TW": "降級為本機單跑",
    },
    "core.degraded_mode.state.failed": {
        "zh": "失败：本机也无法执行",
        "en": "Failed: not runnable locally either",
        "ja": "失敗：ローカルでも実行できません",
        "ko": "실패: 로컬에서도 실행할 수 없습니다",
        "es": "Fallo: tampoco se puede ejecutar en local",
        "fr": "Échec : impossible même en local",
        "de": "Fehlgeschlagen: auch lokal nicht ausführbar",
        "ru": "Сбой: невозможно выполнить и локально",
        "pt": "Falha: não é possível executar nem localmente",
        "zh-TW": "失敗：本機也無法執行",
    },
    "core.degraded_mode.path.dispatch": {
        "zh": "任务转派",
        "en": "task dispatch",
        "ja": "タスク転送",
        "ko": "작업 전달",
        "es": "delegación de tareas",
        "fr": "délégation de tâche",
        "de": "Aufgabenweitergabe",
        "ru": "передача задачи",
        "pt": "delegação de tarefa",
        "zh-TW": "任務轉派",
    },
    "core.degraded_mode.path.approval": {
        "zh": "远端审批",
        "en": "remote approval",
        "ja": "リモート承認",
        "ko": "원격 승인",
        "es": "aprobación remota",
        "fr": "approbation distante",
        "de": "entfernte Freigabe",
        "ru": "удалённое подтверждение",
        "pt": "aprovação remota",
        "zh-TW": "遠端審批",
    },
    "core.degraded_mode.path.resume": {
        "zh": "跨设备续跑",
        "en": "cross-device resume",
        "ja": "デバイス間再開",
        "ko": "기기 간 이어서 실행",
        "es": "reanudación entre dispositivos",
        "fr": "reprise inter-appareils",
        "de": "geräteübergreifende Fortsetzung",
        "ru": "продолжение на другом устройстве",
        "pt": "retomada entre dispositivos",
        "zh-TW": "跨裝置續跑",
    },
    "core.degraded_mode.capability.remote_dispatch": {
        "zh": "跨设备转派",
        "en": "remote dispatch",
        "ja": "デバイス間転送",
        "ko": "기기 간 전달",
        "es": "delegación remota",
        "fr": "délégation distante",
        "de": "entfernte Weitergabe",
        "ru": "удалённая передача",
        "pt": "delegação remota",
        "zh-TW": "跨裝置轉派",
    },
    "core.degraded_mode.capability.remote_approval": {
        "zh": "远端审批",
        "en": "remote approval",
        "ja": "リモート承認",
        "ko": "원격 승인",
        "es": "aprobación remota",
        "fr": "approbation distante",
        "de": "entfernte Freigabe",
        "ru": "удалённое подтверждение",
        "pt": "aprovação remota",
        "zh-TW": "遠端審批",
    },
    "core.degraded_mode.capability.cross_device_resume": {
        "zh": "跨设备续跑",
        "en": "cross-device resume",
        "ja": "デバイス間再開",
        "ko": "기기 간 이어서 실행",
        "es": "reanudación entre dispositivos",
        "fr": "reprise inter-appareils",
        "de": "geräteübergreifende Fortsetzung",
        "ru": "продолжение на другом устройстве",
        "pt": "retomada entre dispositivos",
        "zh-TW": "跨裝置續跑",
    },
    "core.degraded_mode.capability.local_single_run": {
        "zh": "本机单跑",
        "en": "local-only run",
        "ja": "ローカル単独実行",
        "ko": "로컬 단독 실행",
        "es": "ejecución local única",
        "fr": "exécution locale seule",
        "de": "lokaler Einzellauf",
        "ru": "локальный одиночный запуск",
        "pt": "execução local única",
        "zh-TW": "本機單跑",
    },
    "core.degraded_mode.reason.path_unreachable": {
        "zh": "对端不可达",
        "en": "peer unreachable",
        "ja": "相手に到達できません",
        "ko": "상대에 연결할 수 없습니다",
        "es": "el par no es accesible",
        "fr": "pair injoignable",
        "de": "Gegenstelle nicht erreichbar",
        "ru": "узел недоступен",
        "pt": "par inacessível",
        "zh-TW": "對端不可達",
    },
    "core.degraded_mode.reason.path_unknown": {
        "zh": "连通性未知",
        "en": "connectivity unknown",
        "ja": "接続状態が不明",
        "ko": "연결 상태를 알 수 없습니다",
        "es": "conectividad desconocida",
        "fr": "connectivité inconnue",
        "de": "Konnektivität unbekannt",
        "ru": "связность неизвестна",
        "pt": "conectividade desconhecida",
        "zh-TW": "連通性未知",
    },
    "core.degraded_mode.reason.not_completed": {
        "zh": "本次未完成远端协作",
        "en": "no remote cooperation completed this run",
        "ja": "今回リモート協調は完了していません",
        "ko": "이번 실행에서 원격 협업이 완료되지 않았습니다",
        "es": "no se completó cooperación remota en esta ejecución",
        "fr": "aucune coopération distante terminée lors de cette exécution",
        "de": "in diesem Lauf keine entfernte Kooperation abgeschlossen",
        "ru": "в этом запуске удалённая кооперация не завершена",
        "pt": "nenhuma cooperação remota foi concluída nesta execução",
        "zh-TW": "本次未完成遠端協作",
    },
    "core.degraded_mode.reason.local_unavailable": {
        "zh": "本机单跑条件不满足",
        "en": "local-only conditions are not met",
        "ja": "ローカル単独実行の条件を満たしていません",
        "ko": "로컬 단독 실행 조건을 충족하지 못했습니다",
        "es": "no se cumplen las condiciones para ejecutar en local",
        "fr": "les conditions d'exécution locale ne sont pas réunies",
        "de": "Bedingungen für lokalen Lauf nicht erfüllt",
        "ru": "условия локального запуска не выполнены",
        "pt": "as condições para execução local não foram atendidas",
        "zh-TW": "本機單跑條件不滿足",
    },
    "core.degraded_mode.notice.full_coop": {
        "zh": "本次已在 {completed} 个协同环节上真正完成远端协作。",
        "en": "This run truly completed remote work in {completed} cooperation stage(s).",
        "ja": "今回の協調は {completed} 件の段階で実際にリモート完了しました。",
        "ko": "이번에는 {completed}개 협업 단계에서 실제로 원격 완료했습니다.",
        "es": "Esta vez se completaron realmente {completed} etapas de cooperación en remoto.",
        "fr": "Cette fois, {completed} étapes de coopération ont réellement été terminées à distance.",
        "de": "Diesmal wurden {completed} Kooperationsschritte tatsächlich remote abgeschlossen.",
        "ru": "В этот раз реально завершено удалённо этапов кооперации: {completed}.",
        "pt": "Desta vez, {completed} etapas de cooperação foram realmente concluídas remotamente.",
        "zh-TW": "本次已在 {completed} 個協同環節上真正完成遠端協作。",
    },
    "core.degraded_mode.notice.no_paths": {
        "zh": "本次无需协同：应走的协同路径为 0 条。",
        "en": "No cooperation was required this run: zero cooperation paths were required.",
        "ja": "今回は協調が不要でした：予定された協調段階は 0 件です。",
        "ko": "이번에는 협업이 필요하지 않았습니다: 예정된 협업 단계가 0개입니다.",
        "es": "Esta vez no se requirió cooperación: no había etapas de cooperación previstas.",
        "fr": "Cette fois, aucune coopération n'était requise : zéro étape prévue.",
        "de": "Diesmal war keine Kooperation erforderlich: null vorgesehene Schritte.",
        "ru": "В этот раз кооперация не требовалась: запланированных этапов — ноль.",
        "pt": "Desta vez não foi necessária cooperação: zero etapas previstas.",
        "zh-TW": "本次無需協同：應走的協同路徑為 0 條。",
    },
    "core.degraded_mode.notice.degraded": {
        "zh": "本次没有协同成功：应走的 {required} 个协同环节一个都没有完成，已改为在本机单跑。",
        "en": "This run did not cooperate: none of the {required} required cooperation stages completed; it switched to a local-only run.",
        "ja": "今回は協調に成功しませんでした：予定した {required} 件の協調段階が 1 件も完了せず、ローカル単独実行に切り替えました。",
        "ko": "이번에는 협업에 성공하지 못했습니다: 예정된 {required}개 협업 단계 중 완료된 것이 하나도 없어 로컬 단독 실행으로 전환했습니다.",
        "es": "Esta vez no hubo cooperación: ninguna de las {required} etapas previstas se completó; se cambió a ejecución local.",
        "fr": "Cette fois, la coopération a échoué : aucune des {required} étapes prévues n'a été terminée ; bascule en exécution locale.",
        "de": "Diesmal ist die Kooperation gescheitert: Keiner der {required} vorgesehenen Schritte wurde abgeschlossen; Umstellung auf lokalen Lauf.",
        "ru": "В этот раз кооперация не удалась: ни один из {required} запланированных этапов не завершён; переключено на локальный запуск.",
        "pt": "Desta vez a cooperação não ocorreu: nenhuma das {required} etapas previstas foi concluída; mudou para execução local.",
        "zh-TW": "本次沒有協同成功：應走的 {required} 個協同環節一個都沒有完成，已改為在本機單跑。",
    },
    "core.degraded_mode.notice.failed": {
        "zh": "本次只完成了 {completed}/{required} 个协同环节，而且本机也无法执行。",
        "en": "This run completed only {completed}/{required} cooperation stages, and it cannot run locally either.",
        "ja": "今回は {completed}/{required} 件の協調段階のみ完了し、しかもローカルでも実行できません。",
        "ko": "이번에는 {completed}/{required}개 협업 단계만 완료했고, 로컬에서도 실행할 수 없습니다.",
        "es": "Esta vez solo se completaron {completed}/{required} etapas de cooperación, y tampoco se puede ejecutar en local.",
        "fr": "Cette fois, seules {completed}/{required} étapes de coopération ont été terminées, et l'exécution locale est également impossible.",
        "de": "Diesmal wurden nur {completed}/{required} Kooperationsschritte abgeschlossen, und auch lokal ist keine Ausführung möglich.",
        "ru": "В этот раз завершено только {completed}/{required} этапов кооперации, и локально выполнить тоже нельзя.",
        "pt": "Desta vez, apenas {completed}/{required} etapas de cooperação foram concluídas, e também não é possível executar localmente.",
        "zh-TW": "本次只完成了 {completed}/{required} 個協同環節，而且本機也無法執行。",
    },
    "core.degraded_mode.notice.partial": {
        "zh": "本次只完成了 {completed}/{required} 个协同环节，其余环节降级为本机处理。",
        "en": "This run completed only {completed}/{required} cooperation stages; the rest were degraded to local handling.",
        "ja": "今回は {completed}/{required} 件の協調段階のみ完了し、残りはローカル処理に降格しました。",
        "ko": "이번에는 {completed}/{required}개 협업 단계만 완료했고 나머지는 로컬 처리로 강등했습니다.",
        "es": "Esta vez solo se completaron {completed}/{required} etapas de cooperación; el resto se degradó a gestión local.",
        "fr": "Cette fois, seules {completed}/{required} étapes de coopération ont été terminées ; le reste a été dégradé en traitement local.",
        "de": "Diesmal wurden nur {completed}/{required} Kooperationsschritte abgeschlossen; der Rest wurde auf lokale Verarbeitung reduziert.",
        "ru": "В этот раз завершено только {completed}/{required} этапов кооперации; остальные понижены до локальной обработки.",
        "pt": "Desta vez, apenas {completed}/{required} etapas de cooperação foram concluídas; o restante foi degradado para tratamento local.",
        "zh-TW": "本次只完成了 {completed}/{required} 個協同環節，其餘環節降級為本機處理。",
    },
    "core.degraded_mode.notice.stages": {
        "zh": "降级环节：{stages}；不可用能力：{losses}。",
        "en": "Degraded stages: {stages}; unavailable capabilities: {losses}.",
        "ja": "降格した段階：{stages}／利用できない能力：{losses}。",
        "ko": "강등된 단계: {stages}; 사용할 수 없는 능력: {losses}.",
        "es": "Etapas degradadas: {stages}; capacidades no disponibles: {losses}.",
        "fr": "Étapes dégradées : {stages} ; capacités indisponibles : {losses}.",
        "de": "Reduzierte Schritte: {stages}; nicht verfügbare Fähigkeiten: {losses}.",
        "ru": "Понижены этапы: {stages}; недоступные возможности: {losses}.",
        "pt": "Etapas degradadas: {stages}; capacidades indisponíveis: {losses}.",
        "zh-TW": "降級環節：{stages}；不可用能力：{losses}。",
    },
    "core.degraded_mode.notice.stale": {
        "zh": "注意：这次协同证据已过期 {age} 秒，请重新探测。",
        "en": "Note: this cooperation evidence is {age} s old; probe again.",
        "ja": "注意：この協調証拠は {age} 秒前のもので、再検出が必要です。",
        "ko": "주의: 이 협업 증거는 {age}초 지났습니다. 다시 탐지하세요.",
        "es": "Aviso: la evidencia de cooperación tiene {age} s de antigüedad; vuelva a sondear.",
        "fr": "Attention : ces preuves de coopération datent de {age} s ; sondez à nouveau.",
        "de": "Hinweis: Dieser Kooperationsnachweis ist {age} s alt; bitte neu prüfen.",
        "ru": "Внимание: доказательства кооперации устарели на {age} с; выполните повторную проверку.",
        "pt": "Atenção: estas evidências de cooperação têm {age} s; sonde novamente.",
        "zh-TW": "注意：這次協同證據已過期 {age} 秒，請重新探測。",
    },
    "core.degraded_mode.loss.line": {
        "zh": "{capability}（{reason}）",
        "en": "{capability} ({reason})",
        "ja": "{capability}（{reason}）",
        "ko": "{capability}({reason})",
        "es": "{capability} ({reason})",
        "fr": "{capability} ({reason})",
        "de": "{capability} ({reason})",
        "ru": "{capability} ({reason})",
        "pt": "{capability} ({reason})",
        "zh-TW": "{capability}（{reason}）",
    },
    "core.degraded_mode.list_separator": {
        "zh": "、",
        "en": ", ",
        "ja": "、",
        "ko": ", ",
        "es": ", ",
        "fr": ", ",
        "de": ", ",
        "ru": ", ",
        "pt": ", ",
        "zh-TW": "、",
    },
}
