# -*- coding: utf-8 -*-
"""HITL 人工审批协调器（L14）。

单线程前提：本模块与 ``asyncio.Future`` 同生命周期，**只允许在同一个事件循环
线程内**登记 / 等待 / 裁决；在别的线程调用 ``resolve`` / ``cancel`` 不会立刻
报错，但会表现为「偶发不唤醒」——排查成本极高，严禁跨线程使用。

高危工具（删文件、改权限、对外请求、花钱）必须人工确认。本模块只解决
「审批等待」这一件事，不替 ``safety.permission`` 做风险裁决：

- 裁决（allow / confirm）仍由 ``core.superagent_approval_policy.ApprovalPolicy``
  与 ``safety.permission`` 负责；
- 本模块负责把一个审批请求变成**可协程等待的对象**，并把审批方的
  ``resolve``、超时、取消三种唤醒路径收敛到同一份终态记录。

为什么不做全局单例
------------------
审批必须能被实例化多份：单元测试各建一份互不污染；多会话并行时每会话
（或每组会话）一份，避免一个会话的 handler 误 resolve 到另一会话的请求。
模块内**没有任何模块级状态**，请求表全部挂在实例上。

等待不阻塞事件循环
------------------
每个请求持有一个 ``asyncio.Future``。``wait()`` 就是 ``await shield(future)``，
挂起的是等待方协程本身，事件循环照常调度其它协程。``resolve`` 可在任意
协程里同步调用，``set_result`` 一次唤醒全部等待者。

超时
----
请求创建时用 ``loop.call_later`` 挂一个定时器，到点自动落 ``timeout`` 终态
并唤醒等待方；不存在「无人审批就永久挂住」的路径。超时用单调时钟
（``loop.time()``）计时，不受系统改时间影响；``created_at`` / ``expires_at``
是墙钟时间，仅用于审计展示与不变量校验。

取消
----
``cancel(request_id)`` 把 pending 落为 ``cancelled`` 终态并唤醒等待方——
等待方拿到的是「终态为 cancelled 的记录」，不是 ``CancelledError``。
理由：审批请求的取消是**业务事件**，要与「等待方任务自身被取消」区分开；
后者仍按 asyncio 语义抛 ``CancelledError``（``shield`` 保证不误伤其它等待者，
也不改变请求状态）。

重复 resolve 的策略（显式二选一：以幂等为主，冲突时报错）
------------------------------------------------------
- 同一决策重复 resolve：**幂等**，返回既有记录，不改终态、不改原因、
  不改 ``resolved_at``。理由：审批 UI 双击、审计链路重试都可能重复提交，
  重复一次不应把已批准变成异常，更不该覆盖第一次给出的原因；
- 冲突决策（已批准后再拒绝、超时后再批准）：抛 ``ApprovalConflictError``。
  理由：终态必须唯一且不可推翻；冲突说明上游有 bug，静默吞掉会导致
  审计记录与真实操作对不上。

原因存代码，不存文案
--------------------
``reason_code`` 是内核字段，恒为 ``REASON_CODES`` 之一（``auto_timeout`` 等），
审计与跨设备传输只传代码；展示层按 ``approval.reason.<reason_code>`` 的 i18n
词条翻译成当前语种的自然语言。**展示层规格（不是建议）**：永远先显示
``reason_code`` 的翻译；``reason`` 非空时作为附加原话拼接显示——它承载审批人
的原话，不能因为界面语言不同而消失，也不能被翻译替换。面板行数不够时**先折
问题正文**（可只剩首行 + 省略号），原因行必须保留，见 ``approval_panel_body``。
词条缺失时不是"把代码当译文"静默过关：输出串以 ``REASON_MISSING_MARK`` 开头，
标记语言中性（内核里写死中文会重开国际化后门），既让用户知道这是降级显示，
也让测试能把「缺词条」与「翻译正常」两种情形分开断言。``reason`` 未填写时
是空串而不是 ``None``，更不是内核写死的中文兜底串：审批原因天生要被展示，
内核里写死任何一种语言都会给国际化开后门。``actor`` 同理只存不透明标识
（用户 id / 设备 id / ``"cli"``），不塞自然语言描述。

``REASON_CODES`` 的跨设备契约
----------------------------
这 5 个字符串会随审批记录跨设备传输（断点续跑、多设备交接），因此：
**只能追加，不得改名、不得删除**；确需删除时保留原值到 ``retired`` 兼容层
（入口校验接受并映射到替代代码），否则老设备收到新代码会在审批路径上直接
抛 ``ValueError``，表现为「审批无法提交」。

不变量
------
「pending 的请求必然有一个未到期的超时时刻」由 ``assert_invariants()``
机械校验：缺 ``expires_at``、非有限值、不晚于创建时间、已过期仍 pending、
缺少生效定时器，任一命中即判失败。``invariant_violations()`` 返回完整
违规清单，便于测试断言与线上自检。「已过期」的宽限按请求超时相对化并带
下界（``max(0.001, min(CLOCK_GRACE, timeout * 0.1))``）：固定宽限会让短超时
请求的检查变成永假条件，纯相对化又会让 1ms 超时只剩 0.1ms 宽限、把调度抖动
误报成设计缺陷。
"""
from __future__ import annotations

import asyncio
import math
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

__all__ = [
    "PENDING",
    "APPROVED",
    "DENIED",
    "TIMEOUT",
    "CANCELLED",
    "STATES",
    "TERMINAL_STATES",
    "REASON_OPERATOR_APPROVED",
    "REASON_OPERATOR_DENIED",
    "REASON_OPERATOR_CANCELLED",
    "REASON_AUTO_TIMEOUT",
    "REASON_COORDINATOR_CLOSED",
    "REASON_CODES",
    "REASON_I18N_PREFIX",
    "REASON_MISSING_MARK",
    "reason_i18n_key",
    "approval_reason_line",
    "approval_panel_body",
    "CLOCK_GRACE",
    "ApprovalError",
    "ApprovalNotFound",
    "ApprovalConflictError",
    "ApprovalInvariantError",
    "ApprovalRequest",
    "ApprovalCoordinator",
    "grace_for",
]

#: 终态与进行中状态的唯一取值集（顺序即 ``stats()`` 的键序）。
PENDING = "pending"
APPROVED = "approved"
DENIED = "denied"
TIMEOUT = "timeout"
CANCELLED = "cancelled"

STATES = (PENDING, APPROVED, DENIED, TIMEOUT, CANCELLED)
TERMINAL_STATES = frozenset((APPROVED, DENIED, TIMEOUT, CANCELLED))

#: ``approve`` / ``deny`` 的合法写法（只认这两种语义，不做模糊猜测）。
_DECISION_TO_STATE = {
    "approve": APPROVED,
    "approved": APPROVED,
    "deny": DENIED,
    "denied": DENIED,
}

#: 原因代码（内核唯一合法取值）。展示层按 ``approval.reason.<code>`` 的 i18n
#: 词条翻译成当前语种文案；审计记录只存代码，保证跨语种、跨设备可读且长期稳定。
#: 跨设备契约：**只能追加，不得改名、不得删除**；确需删除时保留原值到
#: ``retired`` 兼容层（入口接受旧值并映射到替代代码），否则老设备收到新代码
#: 会在审批路径上直接抛 ``ValueError``。
REASON_OPERATOR_APPROVED = "operator_approved"
REASON_OPERATOR_DENIED = "operator_denied"
REASON_OPERATOR_CANCELLED = "operator_cancelled"
REASON_AUTO_TIMEOUT = "auto_timeout"
REASON_COORDINATOR_CLOSED = "coordinator_closed"
REASON_CODES = (
    REASON_OPERATOR_APPROVED,
    REASON_OPERATOR_DENIED,
    REASON_OPERATOR_CANCELLED,
    REASON_AUTO_TIMEOUT,
    REASON_COORDINATOR_CLOSED,
)

#: 展示层 i18n key 前缀：一个原因代码对应唯一的 ``approval.reason.<code>``。
REASON_I18N_PREFIX = "approval.reason."

#: 词条缺失时的可辨识前缀（**不是译文**）。语言中性：内核只标"这是降级"，
#: 不替任何语种写文案；展示层可整段样式化，测试据此区分两种分支。
REASON_MISSING_MARK = "[i18n-missing]"


def reason_i18n_key(reason_code: str) -> str:
    """原因代码 -> 展示层 i18n key（只给稳定键名，不做翻译）。"""
    if reason_code not in REASON_CODES:
        raise ValueError(
            "未知原因代码 %r，只接受 %s" % (reason_code, list(REASON_CODES))
        )
    return REASON_I18N_PREFIX + reason_code


def approval_reason_line(data: Mapping[str, Any]) -> str:
    """审批原因栏的展示文本（展示层唯一的翻译入口，纯函数）。

    规格（与模块 docstring「原因存代码，不存文案」一致）：``reason_code`` 的
    翻译在前；``reason`` 非空时以审批人原话追加在后。

    **没有 ``reason_code`` 就返回空串**：``ask_panel`` 同时承接普通提问
    （``ask_user`` 工具的常规用法），普通提问不能凭空多出一行「审批原因」。
    这个分支是调用点必须依赖的契约，不是可选优化。

    缺词条 / 未知代码**不抛异常**（审批记录会跨设备携带老代码），但也不能
    把代码当译文静默过关——那会让缺词条的世界里「非空即合格」恒真，用户
    永远看到 ``operator_denied：``。两种情形因此是**可区分**的：

    · 词条存在：``翻译[：原话]``，不含 ``^[a-z][a-z0-9_]*：`` 形态的机器码前缀；
    · 词条缺失：``REASON_MISSING_MARK + " " + 代码[：原话]``，前缀显式标记降级，
      原话仍然保留；同时经 ``i18n._note`` 告警一次，否则没人知道词条没落盘。

    标记用语言中性常量而不是写死中文，理由同模块 docstring：内核不替任何
    语种写文案。
    """
    code = str((data or {}).get("reason_code") or "").strip()
    if not code:
        return ""
    try:
        # 函数内导入：调用时解析属性，测试可替换 i18n.t / i18n._note，
        # 且核心层不在导入期依赖 i18n（避免循环导入）。
        from ..i18n import t, _note
    except Exception:                        # noqa: BLE001 - 无 i18n 时只出代码
        t = None
        _note = None
    key = REASON_I18N_PREFIX + code
    text = ""
    if t is not None and code in REASON_CODES:
        try:
            translated = str(t(key))
        except Exception:                    # noqa: BLE001
            translated = ""
        # t() 缺 key 时**原样返回 key**（见 i18n.t 文档），那不算翻译成功。
        text = "" if translated == key else translated
    if not text:
        if _note is not None:
            _note("缺少 i18n key：%s" % key,
                  "core/approval:approval_reason_line")
        text = REASON_MISSING_MARK + " " + code
    raw = str((data or {}).get("reason") or "").strip()
    return text + "：" + raw if raw else text


def approval_panel_body(question: str, data: Mapping[str, Any]) -> str:
    """把审批原因行并进提问正文，并固定折叠优先级：**问题可折、原因必留**。

    顺序是「原因行在前、问题正文在后」，理由不是排版偏好，而是两条渲染
    路径（`ask_card` 的 Dialog 版与 legacy 版）都做**头部截断**：只保留前
    ``max_lines`` 行、其余折成省略号。原因行若放在末尾，就等于把它交给
    截断裁掉——用户看到的是"按钮还在、为什么审批却没了"。放第一行后，
    无论正文多长，原因行都必然落在保留区里。

    没有 ``reason_code`` 时**原样返回** ``question``（含空串以外的一切
    字节），普通提问的渲染结果不变。
    """
    line = approval_reason_line(data)
    text = str(question or "")
    if not line:
        return text
    return (line + "\n" + text) if text else line

#: 墙钟与单调钟之间的调度误差容忍**上限**；实际宽限按请求超时的 10%
#: 相对化并带 1ms 下界（见 ``grace_for``），避免短超时请求的「已过期」检查
#: 被固定宽限永久掩盖，也避免 1ms 超时把调度抖动误报成设计缺陷。
CLOCK_GRACE = 0.05


def grace_for(timeout: float) -> float:
    """按请求超时计算宽限：``max(0.001, min(CLOCK_GRACE, timeout * 0.1))``。

    上界触顶 50ms、下界兜底 1ms：绝对宽限与最小超时同量级会把「过期仍
    pending」断言变成永假条件（20ms 超时配 50ms 宽限，整个生命周期都不可能
    判违规）；而纯相对化在 1ms 超时下只剩 0.1ms，比事件循环调度精度还小，
    会把调度抖动误报成设计缺陷——误报比漏报更容易毁掉不变量。

    1ms 输入的实际行为：请求照常受理（不拒绝），宽限取 1ms 下界，
    只有在越过截止点 1ms 以上（即创建后约 2ms）仍未转终态时才报违规。
    """
    try:
        seconds = float(timeout)
    except (TypeError, ValueError):
        return CLOCK_GRACE
    if not math.isfinite(seconds) or seconds <= 0:
        return CLOCK_GRACE
    return max(0.001, min(CLOCK_GRACE, seconds * 0.1))


class ApprovalError(Exception):
    """审批协调器异常基类。"""


class ApprovalNotFound(KeyError, ApprovalError):
    """请求 id 不存在。继承 ``KeyError``，兼容按字典语义捕获的调用方。"""


class ApprovalConflictError(ApprovalError):
    """对已终态请求提交了不同的决策（终态不可推翻）。"""


class ApprovalInvariantError(ApprovalError):
    """等待中的请求缺少有效超时时刻（设计缺陷，必须显式失败）。"""


def _require_text(value: Any, field_name: str) -> str:
    """边界校验：必须是非空字符串，且去掉首尾空白。"""
    if not isinstance(value, str):
        raise TypeError("%s 必须是 str，收到 %s" % (field_name, type(value).__name__))
    text = value.strip()
    if not text:
        raise ValueError("%s 不能为空" % field_name)
    return text


def _clean_timeout(value: Any) -> float:
    """超时必须是有限正常数——0 / 负数 / NaN / inf 都拒绝，杜绝无限等待。"""
    if isinstance(value, bool):
        raise TypeError("timeout 必须是数字，收到 bool")
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        raise TypeError("timeout 必须是数字，收到 %s" % type(value).__name__) from None
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("timeout 必须是有限正数，收到 %r" % (value,))
    return seconds


def _normalize_decision(decision: Any) -> str:
    """把 ``approve/approved/deny/denied`` 归一为终态名；其余一律报错。"""
    if not isinstance(decision, str):
        raise TypeError("decision 必须是 str，收到 %s" % type(decision).__name__)
    key = decision.strip().lower()
    state = _DECISION_TO_STATE.get(key)
    if state is None:
        raise ValueError(
            "未知审批决策 %r，只接受 %s"
            % (decision, sorted(_DECISION_TO_STATE))
        )
    return state


def _running_loop() -> Optional[asyncio.AbstractEventLoop]:
    """取当前运行中的事件循环；没有则返回 None（不隐式创建）。"""
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


@dataclass
class ApprovalRequest:
    """一条审批请求（可变记录：状态由协调器在终态时一次性写入）。

    ``created_at`` / ``expires_at`` 为墙钟时间（审计展示用）；``deadline_mono``
    为 ``loop.time()`` 单调时刻，只用于定时与超时判定，不对外展示。
    """

    request_id: str
    session_id: str
    tool_name: str
    risk: str
    summary: Dict[str, Any]
    created_at: float
    expires_at: float
    timeout: float
    deadline_mono: float
    state: str = PENDING
    reason_code: str = ""
    reason: str = ""
    actor: str = ""
    resolved_at: Optional[float] = None
    _future: Optional[asyncio.Future] = field(
        default=None, repr=False, compare=False
    )
    _timer: Any = field(default=None, repr=False, compare=False)

    # ── 只读视图 ────────────────────────────────────────────────
    @property
    def pending(self) -> bool:
        return self.state == PENDING

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL_STATES

    @property
    def timer_armed(self) -> bool:
        """超时定时器是否仍生效（未取消）。"""
        timer = self._timer
        if timer is None:
            return False
        cancelled = getattr(timer, "cancelled", None)
        if callable(cancelled):
            return not bool(cancelled())
        return True

    def remaining(self, now: Optional[float] = None) -> float:
        """距超时的墙钟秒数（可为负，表示已过截止点）。"""
        current = time.time() if now is None else float(now)
        return float(self.expires_at) - current

    def to_dict(self) -> Dict[str, Any]:
        """审计快照：不包含 Future / Timer 等运行时句柄。"""
        return {
            "request_id": self.request_id,
            "session_id": self.session_id,
            "tool_name": self.tool_name,
            "risk": self.risk,
            "summary": dict(self.summary),
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "timeout": self.timeout,
            "state": self.state,
            "reason_code": self.reason_code,
            "reason": self.reason,
            "actor": self.actor,
            "resolved_at": self.resolved_at,
        }

    def __str__(self) -> str:  # pragma: no cover - 仅日志可读性
        return (
            "ApprovalRequest(%s session=%s tool=%s risk=%s state=%s code=%s reason=%r)"
            % (
                self.request_id,
                self.session_id,
                self.tool_name,
                self.risk,
                self.state,
                self.reason_code,
                self.reason,
            )
        )


class ApprovalCoordinator:
    """审批请求登记 / 等待 / 裁决的唯一入口（实例级状态，无模块单例）。

    参数
    ----
    default_timeout : 未显式传 ``timeout`` 时使用的超时秒数（必须为正）。
    clock : 墙钟函数，默认 ``time.time``；仅影响审计时间戳与不变量校验，
        超时唤醒始终走 ``loop.time()`` 单调钟。
    log_hook : 可选日志钩子 ``fn(message: str)``，钩子自身异常会被忽略。

    约束
    ----
    必须在运行中的事件循环内创建请求与等待；``resolve`` / ``cancel`` 也应
    在同一循环线程调用（``asyncio.Future`` 不做跨线程同步）。
    """

    def __init__(
        self,
        *,
        default_timeout: float = 300.0,
        clock: Callable[[], float] = time.time,
        log_hook: Optional[Callable[[str], Any]] = None,
        name: str = "approval",
    ) -> None:
        self._default_timeout = _clean_timeout(default_timeout)
        self._clock = clock
        self._log_hook = log_hook
        self._name = str(name or "approval")
        self._requests: Dict[str, ApprovalRequest] = {}
        self._closed = False

    # ── 生命周期 ────────────────────────────────────────────────
    @property
    def closed(self) -> bool:
        return self._closed

    def __len__(self) -> int:
        return len(self._requests)

    def aclose(self, reason: Optional[str] = None) -> None:
        """关闭协调器：所有 pending 统一落 ``cancelled`` 并唤醒等待方。

        同步实现（只取消定时器与 resolve Future），重复调用安全。
        """
        if self._closed:
            return
        self._closed = True
        for req in list(self._requests.values()):
            if req.pending:
                self._finish(
                    req, CANCELLED, REASON_COORDINATOR_CLOSED, reason
                )

    # ── 登记 ────────────────────────────────────────────────────
    def request(
        self,
        session_id: str,
        tool_name: str,
        risk: str,
        summary: Optional[Mapping] = None,
        *,
        timeout: Optional[float] = None,
        request_id: Optional[str] = None,
        actor: str = "",
    ) -> ApprovalRequest:
        """登记一条审批请求并武装超时定时器，返回可等待的请求对象。

        ``summary`` 是结构化摘要（工具参数、目标路径等），会做一次浅拷贝，
        调用方后续修改原字典不影响审批记录。
        """
        if self._closed:
            raise RuntimeError("ApprovalCoordinator 已关闭，不能再登记审批请求")
        loop = _running_loop()
        if loop is None:
            raise RuntimeError("登记审批请求需要运行中的 asyncio 事件循环")

        sid = _require_text(session_id, "session_id")
        tool = _require_text(tool_name, "tool_name")
        risk_text = _require_text(risk, "risk")
        if summary is None:
            data: Dict[str, Any] = {}
        elif isinstance(summary, Mapping):
            data = dict(summary)
        else:
            raise TypeError("summary 必须是 Mapping 或 None")
        wait_seconds = _clean_timeout(
            self._default_timeout if timeout is None else timeout
        )
        rid = (
            uuid.uuid4().hex
            if request_id is None
            else _require_text(request_id, "request_id")
        )
        if rid in self._requests:
            raise ValueError("request_id 重复：%s" % rid)

        wall_now = float(self._clock())
        mono_now = loop.time()
        req = ApprovalRequest(
            request_id=rid,
            session_id=sid,
            tool_name=tool,
            risk=risk_text,
            summary=data,
            created_at=wall_now,
            expires_at=wall_now + wait_seconds,
            timeout=wait_seconds,
            deadline_mono=mono_now + wait_seconds,
        )
        req._future = loop.create_future()
        self._requests[rid] = req
        # 先入表再武装定时器：回调触发时一定能查到这条请求。
        req._timer = loop.call_later(wait_seconds, self._expire, rid)
        self._log(
            "登记审批 id=%s session=%s tool=%s risk=%s timeout=%.3fs"
            % (rid, sid, tool, risk_text, wait_seconds)
        )
        return req

    # ── 等待 ────────────────────────────────────────────────────
    async def wait(self, request_id: str) -> ApprovalRequest:
        """协程级挂起直到终态；返回终态记录（不抛业务异常）。

        - 已经终态：立即返回；
        - 到点但定时器尚未被调度：就地补一次超时转换，绝不无限等待；
        - 等待方自身被取消：抛 ``CancelledError``，但请求仍保持 pending，
          其它等待者与后续裁决不受影响（``shield``）。
        """
        req = self._get(request_id)
        if not req.pending:
            return req
        loop = _running_loop()
        if loop is not None and loop.time() >= req.deadline_mono:
            self._expire(req.request_id)
            return req
        future = req._future
        if future is None or future.done():
            # 理论上不可达：没有 Future 的 pending 无法唤醒，直接返回现状
            # 而不是把调用方挂死。
            return req
        return await asyncio.shield(future)

    # ── 裁决 ────────────────────────────────────────────────────
    def resolve(
        self,
        request_id: str,
        decision: str,
        reason: Optional[str] = None,
        *,
        actor: str = "",
    ) -> ApprovalRequest:
        """审批方从任意协程调用：批准 / 拒绝并唤醒等待方。

        ``reason`` 只存审批方原样输入的自由文本；原因归类由 ``reason_code``
        承担（``operator_approved`` / ``operator_denied``）。重复提交同一决策
        幂等（返回既有记录，不覆盖原因与时间）；提交与既有终态冲突的决策抛
        ``ApprovalConflictError``。
        """
        target = _normalize_decision(decision)
        req = self._get(request_id)
        if req.pending:
            loop = _running_loop()
            if loop is not None and loop.time() >= req.deadline_mono:
                # 已过截止点但定时器还没被调度：超时优先，不能追认批准。
                self._expire(req.request_id)
        if req.pending:
            code = (
                REASON_OPERATOR_APPROVED
                if target == APPROVED
                else REASON_OPERATOR_DENIED
            )
            return self._finish(req, target, code, reason, actor=actor)
        if req.state == target:
            self._log(
                "重复审批幂等 id=%s state=%s（忽略重复 decision）"
                % (req.request_id, req.state)
            )
            return req
        raise ApprovalConflictError(
            "请求 %s 已是终态 %s，不能改为 %s"
            % (req.request_id, req.state, target)
        )

    def cancel(
        self,
        request_id: str,
        reason: Optional[str] = None,
        *,
        actor: str = "",
    ) -> ApprovalRequest:
        """取消审批请求：pending 落 ``cancelled`` 并唤醒等待方。

        ``reason`` 为调用方自由文本（可为空），归类固定为
        ``REASON_OPERATOR_CANCELLED``。已终态请求原样返回（终态不可降级），
        因此重复取消天然幂等。
        """
        req = self._get(request_id)
        if req.pending:
            return self._finish(
                req, CANCELLED, REASON_OPERATOR_CANCELLED, reason, actor=actor
            )
        self._log(
            "取消已终态请求 id=%s state=%s（保持原终态）"
            % (req.request_id, req.state)
        )
        return req

    # ── 查询 ────────────────────────────────────────────────────
    def get(self, request_id: str) -> ApprovalRequest:
        """按 id 取记录；不存在抛 ``ApprovalNotFound``。"""
        return self._get(request_id)

    def records(
        self,
        *,
        session_id: Optional[str] = None,
        state: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[ApprovalRequest]:
        """按会话 / 终态查询审批记录（创建顺序，``limit`` 取最近 N 条）。"""
        items = list(self._requests.values())
        if session_id is not None:
            items = [r for r in items if r.session_id == session_id]
        if state is not None:
            items = [r for r in items if r.state == state]
        if limit is not None:
            if limit <= 0:
                items = []
            else:
                items = items[-limit:]
        return items

    def pending_requests(
        self, session_id: Optional[str] = None
    ) -> List[ApprovalRequest]:
        """当前仍挂起的请求（可按会话过滤）。"""
        return self.records(session_id=session_id, state=PENDING)

    def stats(self) -> Dict[str, Any]:
        """统计快照：各终态计数、请求总数、涉及会话数、关闭标记。"""
        counts = {key: 0 for key in STATES}
        sessions = set()
        for req in self._requests.values():
            counts[req.state] = counts.get(req.state, 0) + 1
            sessions.add(req.session_id)
        return {
            "total": len(self._requests),
            "pending": counts[PENDING],
            "approved": counts[APPROVED],
            "denied": counts[DENIED],
            "timeout": counts[TIMEOUT],
            "cancelled": counts[CANCELLED],
            "sessions": len(sessions),
            "closed": self._closed,
        }

    # ── 不变量 ──────────────────────────────────────────────────
    def invariant_violations(self, now: Optional[float] = None) -> List[str]:
        """返回所有「pending 但超时时刻无效」的违规描述（空列表为健康）。

        判定项：缺 ``expires_at``、非有限值、不晚于 ``created_at``、
        已过期仍 pending、缺少生效的定时器。``now`` 缺省取墙钟。
        """
        current = float(self._clock() if now is None else now)
        violations: List[str] = []
        for req in self._requests.values():
            if not req.pending:
                continue
            if req.expires_at is None:
                violations.append(
                    "%s: pending 但缺少超时时刻（expires_at=None）" % req.request_id
                )
                continue
            try:
                expires = float(req.expires_at)
            except (TypeError, ValueError):
                violations.append(
                    "%s: 超时时刻不是数字（%r）" % (req.request_id, req.expires_at)
                )
                continue
            if not math.isfinite(expires):
                violations.append(
                    "%s: 超时时刻非有限值（%r）" % (req.request_id, req.expires_at)
                )
                continue
            if expires <= float(req.created_at):
                violations.append(
                    "%s: 超时时刻不晚于创建时间（created=%r expires=%r）"
                    % (req.request_id, req.created_at, req.expires_at)
                )
            if expires + grace_for(req.timeout) < current:
                violations.append(
                    "%s: pending 但超时时刻已过（过期 %.3fs，宽限 %.3fs）"
                    % (
                        req.request_id,
                        current - expires,
                        grace_for(req.timeout),
                    )
                )
            if not req.timer_armed:
                violations.append(
                    "%s: pending 但没有生效的超时定时器" % req.request_id
                )
        return violations

    def assert_invariants(self, now: Optional[float] = None) -> None:
        """违规即抛 ``ApprovalInvariantError``（设计缺陷必须响亮失败）。"""
        violations = self.invariant_violations(now)
        if violations:
            raise ApprovalInvariantError(
                "pending 请求缺少有效超时时刻：\n  - " + "\n  - ".join(violations)
            )

    # ── 内部 ────────────────────────────────────────────────────
    def _get(self, request_id: str) -> ApprovalRequest:
        req = self._requests.get(str(request_id))
        if req is None:
            raise ApprovalNotFound("审批请求不存在：%s" % request_id)
        return req

    def _expire(self, request_id: str) -> None:
        """定时器回调：到点把 pending 落 ``timeout`` 并唤醒等待方。"""
        req = self._requests.get(request_id)
        if req is None or not req.pending:
            return
        self._finish(req, TIMEOUT, REASON_AUTO_TIMEOUT, None)

    def _finish(
        self,
        req: ApprovalRequest,
        state: str,
        reason_code: str,
        reason: Optional[str] = None,
        *,
        actor: str = "",
    ) -> ApprovalRequest:
        """写入终态、解除定时器、唤醒全部等待者（唯一终态写入口）。

        ``reason_code`` 必须属于 ``REASON_CODES``；``reason`` 只保存审批方
        原样输入的自由文本，空输入落空串（不是 ``None``），由展示层按代码
        翻译兜底文案。
        """
        if reason_code not in REASON_CODES:
            raise ValueError("未知原因代码 %r，只接受 %s"
                             % (reason_code, list(REASON_CODES)))
        text = "" if reason is None else str(reason).strip()
        req.state = state
        req.reason_code = reason_code
        req.reason = text
        req.actor = str(actor or "")
        req.resolved_at = float(self._clock())
        timer = req._timer
        req._timer = None
        if timer is not None:
            cancel = getattr(timer, "cancel", None)
            if callable(cancel):
                cancel()
        future = req._future
        if future is not None and not future.done():
            future.set_result(req)
        self._log(
            "审批终态 id=%s session=%s tool=%s state=%s code=%s reason=%r"
            % (
                req.request_id,
                req.session_id,
                req.tool_name,
                state,
                req.reason_code,
                req.reason,
            )
        )
        return req

    def _log(self, message: str) -> None:
        if self._log_hook is None:
            return
        try:
            self._log_hook("[%s] %s" % (self._name, message))
        except Exception:  # noqa: BLE001 - 日志钩子不能反向打断审批链路
            pass
