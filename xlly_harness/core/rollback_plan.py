# -*- coding: utf-8 -*-
"""回滚计划：一组动作做到一半出事，算出「按什么顺序撤、撤到什么程度算干净」。

职责边界（本模块只做计划，不做执行）
------------------------------------
本模块**没有** ``runner`` 参数，也**从不调用** :attr:`Step.inverse`。它只做两件事：

1. :meth:`RollbackPlan.rollback` —— 根据「已执行集合」算出计划：
   哪些步骤要按什么顺序撤（``to_revert``，逆序），哪些步骤**不可逆**必须人工
   介入（``irreversible_steps``，独立字段，不是某个布尔值里的附属信息）；
   这是**纯函数**，不改任何状态、不碰磁盘、不调用外部代码。
2. :meth:`RollbackPlan.settle` —— 接收上层**回报**的执行结果
   :class:`StepReport`（``ok`` + ``error``），把它折叠成
   :class:`RollbackResult`。失败回报会让计划立刻「停手」，拒绝再派发后续步骤。

为什么把执行拆出去
------------------
计划器算错只给出一份错清单，人看一眼能发现；执行器算错是**已经删了不该删的
东西**。两者的失效代价不在一个量级，所以本模块不持有执行权。``Step.inverse``
是随步骤携带的数据（说明文本或上层自己的可调用对象），执行者由上层扮演，
本模块只认它回报的事实。

五条不肯让步的语义
------------------
1. **``None`` 不是 ``False``**。``irreversible=None``（没说）与 ``False``
   （明确可逆）在类型上分开；计划构造时遇到 ``None`` 直接抛
   :class:`UndeclaredReversibilityError`（``code == "undeclared_reversibility"``）。
   把沉默当成「可逆」是最容易把用户数据搞丢的默认值，本模块不替调用方填这个空。
2. **三态结论**。:class:`RollbackOutcome` 只有 ``FULL`` / ``PARTIAL`` /
   ``NONE`` 三个显式成员，没有 ``None``。计划态下 ``FULL`` 表示「全部已执行
   步骤都可逆」，``PARTIAL`` 表示「存在不可逆步骤，撤完也回不到干净状态」；
   执行态下沿用同一枚举，含义见 :class:`RollbackResult`。
3. **只回滚已执行的，且严格逆序**。撤销顺序锚定在**步骤的声明顺序**（``steps``
   入参顺序）上取逆，而不是 ``list(executed).reverse()``。所以把 ``executed``
   打乱传入、或干脆传 ``set``，得到的顺序仍是声明顺序的逆序。
4. **中途失败立即停手**。收到 ``ok=False`` 的回报后，计划把 ``stopped_at``
   钉在该步，之后 :meth:`RollbackPlan.settle` 一律拒绝（``halted_plan``），
   :meth:`RollbackPlan.rollback` 也不再派发新步骤。已撤掉的部分原样保留在
   ``reverted_steps`` 里——现场不被第二轮回滚搅乱。
5. **幂等落到具体层**。已经 ``settle`` 成功过的步骤不会再出现在任何计划里；
   对同一 ``executed`` 集合再调一次 ``rollback``，没有可做的动作就返回 ``NONE``
   （``reason_code == "already_reverted"``）。重复 ``settle`` 同一步骤则显式报
   ``duplicate_settle``，不做静默 no-op——静默会让「到底撤没撤」查不出来。

状态机一览
----------
``rollback``（计划）→ 上层执行 → ``settle``（回报）→ ``result``（聚合）。
三个出口的字段分工：

* :class:`RollbackPlanResult`：``to_revert``（要撤的，逆序）、
  ``irreversible_steps``（撤不了的，需人工）、``already_settled``（早就处置过）、
  ``halted_at``（之前在哪步停的手）；
* :class:`RollbackResult`：``reverted_steps``（已撤成功的）、
  ``skipped_steps``（应撤而未撤的全部：``blocked_steps`` + 失败点及其之后）、
  ``blocked_steps``（其中**不可逆、只能人工介入**的部分）、
  ``pending_steps``（还没回报、仍可继续的）、``asked_steps``（本次询问涉及的
  全部步骤号）、``stopped_at``、``error``。

``blocked_steps`` 单列出来，是为了不在执行视图里把两种完全不同的事混成一个
tuple：``skipped`` 里既有「想撤但撤不了（不可逆）」，也有「因为前面失败所以
没轮到」；前者要人，后者只是停手。``skipped_steps`` 仍是两者的并集，便于一眼
看全「还有多少没回到干净状态」。

``reverted_steps``、``skipped_steps``、``blocked_steps``、``pending_steps``
永远是 ``tuple``；空 ``tuple`` 表示「确实没有」，``None`` 一律不出现。

五个清单满足一条可校验的守恒：``reverted`` / ``skipped`` / ``pending`` 是
``asked_steps`` 的一个划分（两两不相交、并集相等），``blocked ⊆ skipped``。
:class:`RollbackResult` 的 ``__post_init__`` 在构造时校验，
``len(reverted) + len(skipped) + len(pending) == len(asked_steps)`` 必须成立，
否则抛 :class:`InconsistentResultError`。「算漏一步」和「同一步被算两次」都
不可能悄悄出现在结果里。

不可逆步骤的处置
----------------
不可逆步骤**不中止**计划：它进入 ``irreversible_steps``，其前后的可逆步骤照常
进入 ``to_revert``。理由与第 4 条相反——它从头到尾没被触碰，现场没乱；而
「因为最上面一步撤不回，就连下面能撤的也不撤」只会扩大损失。它会在每一次
``rollback`` 里持续出现，直到调用方自己完成人工恢复；本模块不会把它悄悄
标成「已处理」。

国际化的边界
------------
本模块自带 10 语种词条块（:data:`I18N_ENTRIES`），但**不改**
``xlly_harness/i18n.py`` 与语种数据文件；出文案的唯一出口是
:func:`format_message`，其第一个形参叫 ``msg_key`` 而不是 ``key``——调用方常把
占位符展开成关键字参数，若某个占位符恰好叫 ``key``，同名形参会触发
``TypeError: got multiple values for argument 'key'``，本项目已踩过两次。
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, Iterable, Mapping, Optional, Tuple, Union

__all__ = [
    "LANG_KEYS",
    "DEFAULT_LANG",
    "RollbackOutcome",
    "RollbackPlanError",
    "UndeclaredReversibilityError",
    "UnknownStepError",
    "InvalidStepError",
    "InconsistentResultError",
    "Step",
    "StepReport",
    "RollbackPlanResult",
    "RollbackResult",
    "RollbackPlan",
    "I18N_ENTRIES",
    "MESSAGE_KEYS",
    "RESULT_MESSAGE_KEYS",
    "ERROR_MESSAGE_KEYS",
    "format_message",
]

#: 语种键与 ``xlly_harness/i18n.py`` 的 ``LANGS`` 一致（含 ``zh-TW``）。
LANG_KEYS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

DEFAULT_LANG = "zh"

# ── 结论码 ────────────────────────────────────────────────────────
REASON_PLANNED = "planned"
REASON_IRREVERSIBLE_PRESENT = "irreversible_present"
REASON_FULLY_REVERTED = "fully_reverted"
REASON_IRREVERSIBLE_SKIPPED = "irreversible_skipped"
REASON_STOPPED_ON_ERROR = "stopped_on_error"
REASON_PENDING = "pending_steps"
REASON_NOTHING_EXECUTED = "nothing_executed"
REASON_ALREADY_REVERTED = "already_reverted"
REASON_HALTED = "halted"

REASON_CODES = (
    REASON_PLANNED,
    REASON_IRREVERSIBLE_PRESENT,
    REASON_FULLY_REVERTED,
    REASON_IRREVERSIBLE_SKIPPED,
    REASON_STOPPED_ON_ERROR,
    REASON_PENDING,
    REASON_NOTHING_EXECUTED,
    REASON_ALREADY_REVERTED,
    REASON_HALTED,
)

# ── 消息 key ──────────────────────────────────────────────────────
PLAN_FULL = "core.rollback_plan.plan.full"
PLAN_PARTIAL = "core.rollback_plan.plan.partial"
PLAN_HALTED = "core.rollback_plan.plan.halted"

RESULT_FULL = "core.rollback_plan.result.full"
RESULT_PARTIAL_IRREVERSIBLE = "core.rollback_plan.result.partial_irreversible"
RESULT_PARTIAL_STOPPED = "core.rollback_plan.result.partial_stopped"
RESULT_PARTIAL_PENDING = "core.rollback_plan.result.partial_pending"
RESULT_NONE_NOTHING = "core.rollback_plan.result.none_nothing_executed"
RESULT_NONE_ALREADY = "core.rollback_plan.result.none_already_reverted"

ERROR_GENERIC = "core.rollback_plan.error.generic"
ERROR_UNDECLARED = "core.rollback_plan.error.undeclared_reversibility"
ERROR_UNKNOWN_STEP = "core.rollback_plan.error.unknown_step"
ERROR_DUPLICATE_STEP = "core.rollback_plan.error.duplicate_step"
ERROR_INVALID_STEP = "core.rollback_plan.error.invalid_step"
ERROR_INVALID_EXECUTED = "core.rollback_plan.error.invalid_executed"
ERROR_DUPLICATE_SETTLE = "core.rollback_plan.error.duplicate_settle"
ERROR_HALTED_PLAN = "core.rollback_plan.error.halted_plan"
ERROR_NOT_REVERSIBLE = "core.rollback_plan.error.not_reversible"
ERROR_NOT_EXECUTED = "core.rollback_plan.error.not_executed"
ERROR_OUT_OF_ORDER = "core.rollback_plan.error.out_of_order"

#: 结论码 → 结果文案 key。测试据此检查词条齐全。
RESULT_MESSAGE_KEYS = {
    REASON_PLANNED: PLAN_FULL,
    REASON_IRREVERSIBLE_PRESENT: PLAN_PARTIAL,
    REASON_HALTED: PLAN_HALTED,
    REASON_FULLY_REVERTED: RESULT_FULL,
    REASON_IRREVERSIBLE_SKIPPED: RESULT_PARTIAL_IRREVERSIBLE,
    REASON_STOPPED_ON_ERROR: RESULT_PARTIAL_STOPPED,
    REASON_PENDING: RESULT_PARTIAL_PENDING,
    REASON_NOTHING_EXECUTED: RESULT_NONE_NOTHING,
    REASON_ALREADY_REVERTED: RESULT_NONE_ALREADY,
}

#: 异常码 → 异常文案 key。
ERROR_MESSAGE_KEYS = {
    "rollback_plan_error": ERROR_GENERIC,
    "undeclared_reversibility": ERROR_UNDECLARED,
    "unknown_step": ERROR_UNKNOWN_STEP,
    "duplicate_step": ERROR_DUPLICATE_STEP,
    "invalid_step": ERROR_INVALID_STEP,
    "invalid_executed": ERROR_INVALID_EXECUTED,
    "duplicate_settle": ERROR_DUPLICATE_SETTLE,
    "halted_plan": ERROR_HALTED_PLAN,
    "not_reversible": ERROR_NOT_REVERSIBLE,
    "not_executed": ERROR_NOT_EXECUTED,
    "out_of_order": ERROR_OUT_OF_ORDER,
}

#: 所有 key 的汇总；测试据此检查词条与语种齐全。
MESSAGE_KEYS = tuple(RESULT_MESSAGE_KEYS.values()) + tuple(ERROR_MESSAGE_KEYS.values())


class RollbackOutcome(str, Enum):
    """三态结论。三个成员都是显式值，任何一种都不由 ``None`` 表示。"""

    FULL = "full"
    PARTIAL = "partial"
    NONE = "none"


class RollbackPlanError(ValueError):
    """回滚计划的配置/参数错误。

    带三个机器可读字段：

    * ``code``：机器码（``undeclared_reversibility`` 等），调用方可据此分支；
    * ``message_key``：文案 key，交给 :func:`format_message` 渲染；
    * ``params``：渲染用的占位符。

    异常文本在构造时就按 ``zh`` 渲染好，交给 ``ValueError`` 承载，便于日志直接
    可读；需要别的语种时用 ``message_key`` + ``params`` 重新渲染。
    """

    code = "rollback_plan_error"
    message_key = ERROR_GENERIC

    def __init__(self, code: Optional[str] = None,
                 message_key: Optional[str] = None,
                 **params: Any) -> None:
        self.code = code or type(self).code
        self.message_key = message_key or type(self).message_key
        self.params = dict(params)
        super().__init__(format_message(self.message_key, DEFAULT_LANG, **self.params))


class UndeclaredReversibilityError(RollbackPlanError):
    """``irreversible=None``：调用方没说这一步能不能撤。

    「没说」不等于「可逆」，本模块拒绝把沉默翻译成任何一个结论。
    """

    code = "undeclared_reversibility"
    message_key = ERROR_UNDECLARED


class UnknownStepError(RollbackPlanError):
    """``executed`` 或回报里出现了计划中不存在的步骤号。"""

    code = "unknown_step"
    message_key = ERROR_UNKNOWN_STEP


class InvalidStepError(RollbackPlanError):
    """步骤字段类型或取值非法。"""

    code = "invalid_step"
    message_key = ERROR_INVALID_STEP


class InconsistentResultError(RollbackPlanError):
    """结果对象自身不守恒：四个清单不是「本次询问的步骤」的一个划分。

    三条不变量由 :class:`RollbackResult` 的 ``__post_init__`` 强制：

    1. ``blocked ⊆ skipped``；
    2. ``reverted`` / ``skipped`` / ``pending`` 两两不相交（同一清单内也不许重复）；
    3. ``len(reverted) + len(skipped) + len(pending) == len(asked_steps)``，
       且三者并集恰好等于 ``asked_steps``。

    违反说明有人绕过 :meth:`RollbackPlan.result` 直接构造结果，或者在折叠逻辑里
    写漏了分支。按实现错误当场拒绝，不做宽容归一。这类错误**不带用户文案**
    （``message_key`` 为空）：它不是用户输入能触发的问题，硬翻成 10 种语言只会
    让日志更难读。可对照 ``core/degraded_mode.py`` 的 ``ImplementationError``。
    """

    code = "inconsistent_result"
    message_key = ""

    def __init__(self, detail: str) -> None:
        self.code = type(self).code
        self.message_key = ""
        self.params = {"detail": detail}
        ValueError.__init__(self, detail)


def _invalid_step(field_name: str, value: Any) -> InvalidStepError:
    return InvalidStepError(field=field_name, value=_render_value(value))


def _render_value(value: Any) -> str:
    """把任意值渲染成单行短文本，供错误文案使用。"""
    try:
        text = str(value)
    except Exception:  # pragma: no cover - 极端对象的 __str__ 抛错
        text = "<unprintable>"
    text = " ".join(text.split())
    if len(text) > 80:
        text = text[:77] + "..."
    return text


def _render_ids(ids: Iterable[int]) -> str:
    """把步骤号元组渲染成 ``"3, 2, 1"``；空集合渲染成空串。"""
    return ", ".join(str(item) for item in ids)


def _summarise_text(text: Any) -> str:
    """把上层给的错误文本压成单行摘要，限长 200 字符。"""
    if text is None:
        return ""
    try:
        raw = str(text)
    except Exception:  # pragma: no cover - 极端对象的 __str__ 抛错
        raw = "<unprintable>"
    line = " ".join(raw.split())
    if len(line) > 200:
        line = line[:197] + "..."
    return line


@dataclass(frozen=True)
class Step:
    """一个可撤销/不可撤销的动作声明。

    字段
    ----
    * ``step_id``：从 1 起的正整数，布尔值不算（``True`` 会被拒绝）；
    * ``action``：正向动作的说明文本（给人看，本模块不解析）；
    * ``inverse``：逆动作说明文本，或调用方自己的可调用对象。**本模块从不调用
      它**，只是随步骤一起保管，执行由上层负责；
    * ``irreversible``：显式布尔。``False`` = 明确可逆，``True`` = 明确不可逆，
      ``None`` = 未声明。**没有默认值**，必须由调用方写出来；``None`` 会在
      :class:`RollbackPlan` 构造时被拒绝。
    """

    step_id: int
    action: str
    inverse: Union[str, Callable[[], Any]]
    irreversible: Optional[bool]

    def __post_init__(self) -> None:
        if isinstance(self.step_id, bool) or not isinstance(self.step_id, int):
            raise _invalid_step("step_id", self.step_id)
        if self.step_id < 1:
            raise _invalid_step("step_id", self.step_id)
        if not isinstance(self.action, str) or not self.action.strip():
            raise _invalid_step("action", self.action)
        if not isinstance(self.inverse, str) and not callable(self.inverse):
            raise _invalid_step("inverse", self.inverse)
        if self.irreversible is not None and not isinstance(self.irreversible, bool):
            raise _invalid_step("irreversible", self.irreversible)

    @property
    def reversibility(self) -> str:
        """三态视图：``"unspecified"`` / ``"reversible"`` / ``"irreversible"``。

        ``unspecified`` 与 ``reversible`` 是不同的字符串——这是第 1 条语义在
        数据层面的落点，任何下游都不该把前者折叠成后者。
        """
        if self.irreversible is None:
            return "unspecified"
        return "irreversible" if self.irreversible else "reversible"


@dataclass(frozen=True)
class StepReport:
    """上层对一次逆操作执行结果的回报（纯数据，本模块不产生执行）。

    * ``step_id``：被执行的步骤号；
    * ``ok``：是否成功；
    * ``error``：失败原因摘要，成功时可为 ``None``。

    本对象只描述**已经发生的事**。本模块据此记账，不据此执行任何东西。
    """

    step_id: int
    ok: bool
    error: Optional[str] = None

    def __post_init__(self) -> None:
        if isinstance(self.step_id, bool) or not isinstance(self.step_id, int):
            raise _invalid_step("step_id", self.step_id)
        if self.step_id < 1:
            raise _invalid_step("step_id", self.step_id)
        if not isinstance(self.ok, bool):
            raise _invalid_step("ok", self.ok)
        if self.error is not None and not isinstance(self.error, str):
            raise _invalid_step("error", self.error)


@dataclass(frozen=True)
class RollbackPlanResult:
    """一份**回滚计划**：要撤什么、撤不了什么。不含任何执行结果。

    ``to_revert`` 与 ``irreversible_steps`` 是两个并列字段——「不可逆」在结构上
    可见，不需要到某个布尔字段里去找。
    """

    outcome: RollbackOutcome
    to_revert: Tuple[int, ...] = ()
    irreversible_steps: Tuple[int, ...] = ()
    already_settled: Tuple[int, ...] = ()
    halted_at: Optional[int] = None
    reason_code: str = REASON_PLANNED
    message_key: str = PLAN_FULL
    message_params: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RollbackResult:
    """把上层回报折叠之后的执行视图。

    ``reverted_steps`` / ``skipped_steps`` / ``blocked_steps`` / ``pending_steps``
    永不 ``None``：空 ``tuple`` 表示「确实没有」。

    ``skipped_steps`` 是「应撤而未撤」的并集，``blocked_steps`` 是其中**不可逆**
    的那部分（``blocked_steps ⊆ skipped_steps``）。``stopped_at`` 给出失败点，
    于是「已回滚到哪」「不可逆需人工」「因停手未轮到」「仍在队列里」四件事
    各自有字段，不需要从一句话里猜。

    ``asked_steps`` 是**本次询问涉及的全部步骤号**（声明顺序）。四个清单是它的
    一个划分：``reverted`` / ``skipped`` / ``pending`` 两两不相交、并集恰好等于
    ``asked_steps``，``blocked`` 是 ``skipped`` 的子集。``__post_init__`` 把这两条
    关系与计数守恒一起校验，任何一条不满足都抛
    :class:`InconsistentResultError`——结果对象自己就能证明「没算漏、没重复算」，
    不必让调用方再拿 ``executed`` 去对账。

    于是计数守恒的读法固定为：

    ``len(reverted_steps) + len(skipped_steps) + len(pending_steps) == len(asked_steps)``
    """

    outcome: RollbackOutcome
    reverted_steps: Tuple[int, ...] = ()
    skipped_steps: Tuple[int, ...] = ()
    blocked_steps: Tuple[int, ...] = ()
    pending_steps: Tuple[int, ...] = ()
    asked_steps: Tuple[int, ...] = ()
    stopped_at: Optional[int] = None
    error: Optional[str] = None
    reason_code: str = REASON_FULLY_REVERTED
    message_key: str = RESULT_FULL
    message_params: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        groups = (
            ("reverted_steps", self.reverted_steps),
            ("skipped_steps", self.skipped_steps),
            ("blocked_steps", self.blocked_steps),
            ("pending_steps", self.pending_steps),
            ("asked_steps", self.asked_steps),
        )
        for name, value in groups:
            if not isinstance(value, tuple):
                raise InconsistentResultError(
                    "%s 必须是 tuple，实际是 %s" % (name, type(value).__name__))
            for item in value:
                if isinstance(item, bool) or not isinstance(item, int) or item < 1:
                    raise InconsistentResultError(
                        "%s 含非法步骤号 %r" % (name, item))
        reverted = self.reverted_steps
        skipped = self.skipped_steps
        pending = self.pending_steps
        blocked = self.blocked_steps
        if len(set(blocked) - set(skipped)):
            raise InconsistentResultError(
                "blocked 不是 skipped 的子集：blocked=%r skipped=%r"
                % (blocked, skipped))
        covered = set(reverted) | set(skipped) | set(pending)
        total = len(reverted) + len(skipped) + len(pending)
        if len(covered) != total:
            raise InconsistentResultError(
                "reverted/skipped/pending 不两两不相交：reverted=%r skipped=%r "
                "pending=%r" % (reverted, skipped, pending))
        if covered != set(self.asked_steps):
            raise InconsistentResultError(
                "计数守恒被破坏：len(reverted)+len(skipped)+len(pending)=%d，"
                "本次询问 %d 步 %r，并集却是 %r"
                % (total, len(self.asked_steps), self.asked_steps,
                   tuple(sorted(covered))))


class RollbackPlan:
    """一组步骤的撤销计划。

    构造时做完全部结构校验（步骤号从 1 起、严格递增、不重复、
    ``irreversible`` 已声明），此后本对象只记录两件事：哪些步骤已经处置
    （``settle`` 成功）以及是否已经在某一步停手。它不持有执行器。

    生命周期：实例账本只属于**一次**回滚会话
    ------------------------------------------
    ``_settled`` / ``_halted_at`` 是累积在对象里的，对象不区分「谁在问」。
    同一份计划被两个执行器共享时，甲 ``settle(3)`` 之后再问，乙看到的
    ``to_revert`` 里就没有 3 了——乙会以为自己已经撤过第 3 步，于是静默少撤，
    而账本显示「全撤完了」。共享一个计划对象，等于把两个执行器的进度合并成
    一本账，谁少做了什么永远查不出来（实测读数见
    ``tests/rollback_plan_test.py::LifecycleTest``）。跨会话（跨设备交接、重连续跑）
    必须 ``RollbackPlan(steps)`` 新建实例，并由新的执行方重新 ``settle`` 已结算的
    步骤：计划对象不是可以传来传去的「已办收据」，而是一本只在一次会话内有意义的
    流水账。
    """

    def __init__(self, steps: Iterable[Step]) -> None:
        self._steps = self._validate(steps)
        self._by_id: Dict[int, Step] = {item.step_id: item for item in self._steps}
        self._settled: set = set()
        self._halted_at: Optional[int] = None
        self._error: Optional[str] = None

    # ── 只读视图 ──────────────────────────────────────────────────
    @property
    def steps(self) -> Tuple[Step, ...]:
        """按声明顺序返回步骤。"""
        return self._steps

    @property
    def settled_steps(self) -> Tuple[int, ...]:
        """已经处置成功（撤回成功）的步骤号，按声明顺序。"""
        return tuple(item.step_id for item in self._steps if item.step_id in self._settled)

    @property
    def halted_at(self) -> Optional[int]:
        """在此步骤上收到失败回报后停手；没停过则为 ``None``。"""
        return self._halted_at

    def step(self, step_id: int) -> Step:
        """按步骤号取步骤；未知步骤号抛 :class:`UnknownStepError`。"""
        if isinstance(step_id, bool) or not isinstance(step_id, int):
            raise _invalid_step("step_id", step_id)
        found = self._by_id.get(step_id)
        if found is None:
            raise UnknownStepError(step=step_id)
        return found

    # ── 第一段：产出计划（纯函数，零副作用）──────────────────────
    def rollback(self, executed: Iterable[int] = ()) -> RollbackPlanResult:
        """算出撤销计划；不执行、不改变任何状态。

        ``to_revert`` 是「可逆且尚未处置」的步骤号，按**声明顺序的逆序**排列。
        顺序取自 ``self._steps``，与 ``executed`` 的传入顺序无关，所以传 ``set``
        或打乱的列表都得到同一份计划。
        """
        ids = self._normalise_executed(executed)
        if not ids:
            return self._plan(RollbackOutcome.NONE, REASON_NOTHING_EXECUTED,
                              {"steps": ""})
        irreversible = tuple(
            sid for sid in reversed(ids)
            if sid not in self._settled and self._by_id[sid].irreversible
        )
        settled = tuple(sid for sid in ids if sid in self._settled)
        if self._halted_at is not None:
            return self._plan(
                RollbackOutcome.PARTIAL, REASON_HALTED,
                {"step": self._halted_at, "error": self._error or ""},
                irreversible_steps=irreversible,
                already_settled=settled,
                halted_at=self._halted_at,
            )
        to_revert = tuple(
            sid for sid in reversed(ids)
            if sid not in self._settled and not self._by_id[sid].irreversible
        )
        if not to_revert and not irreversible:
            return self._plan(RollbackOutcome.NONE, REASON_ALREADY_REVERTED,
                              {"steps": _render_ids(settled)}, already_settled=settled)
        reason = REASON_IRREVERSIBLE_PRESENT if irreversible else REASON_PLANNED
        outcome = RollbackOutcome.PARTIAL if irreversible else RollbackOutcome.FULL
        params = {
            "count": len(to_revert),
            "steps": _render_ids(to_revert),
            "blocked_count": len(irreversible),
            "blocked": _render_ids(irreversible),
        }
        return self._plan(outcome, reason, params, to_revert=to_revert,
                          irreversible_steps=irreversible, already_settled=settled)

    # ── 第二段：接收回报（不改执行，只记账）──────────────────────
    def settle(self, executed: Iterable[int], report: StepReport) -> RollbackResult:
        """记录上层对一步逆操作的回报，并返回聚合视图。

        只接受「已执行、可逆、尚未处置、且正好轮到它」的步骤：顺序错了报
        ``out_of_order``，重复回报报 ``duplicate_settle``，回报不可逆步骤报
        ``not_reversible``，停手之后再回报报 ``halted_plan``。失败回报会把计划
        钉在 ``stopped_at`` 上，之后不再接受任何回报。
        """
        if not isinstance(report, StepReport):
            raise _invalid_step("report", type(report).__name__)
        ids = self._normalise_executed(executed)
        if self._halted_at is not None:
            raise RollbackPlanError("halted_plan", ERROR_HALTED_PLAN, step=self._halted_at)
        item = self.step(report.step_id)
        if report.step_id not in ids:
            raise RollbackPlanError("not_executed", ERROR_NOT_EXECUTED, step=item.step_id)
        if item.irreversible:
            raise RollbackPlanError("not_reversible", ERROR_NOT_REVERSIBLE,
                                    step=item.step_id)
        if item.step_id in self._settled:
            raise RollbackPlanError("duplicate_settle", ERROR_DUPLICATE_SETTLE,
                                    step=item.step_id)
        expected = self._next_expected(ids)
        if expected != item.step_id:
            raise RollbackPlanError("out_of_order", ERROR_OUT_OF_ORDER,
                                    step=item.step_id, expected=expected or 0)
        if report.ok:
            self._settled.add(item.step_id)
        else:
            self._halted_at = item.step_id
            self._error = _summarise_text(report.error) or "failed"
        return self.result(ids)

    def result(self, executed: Iterable[int] = ()) -> RollbackResult:
        """只看当前状态，不产生新的记账。"""
        ids = self._normalise_executed(executed)
        if not ids:
            return self._result(RollbackOutcome.NONE, (), (), (),
                                REASON_NOTHING_EXECUTED, {"steps": ""}, asked=ids)
        reverted = tuple(sid for sid in reversed(ids) if sid in self._settled)
        if self._halted_at is not None:
            halted_index = ids.index(self._halted_at) if self._halted_at in ids else -1
            blocked = tuple(
                sid for sid in reversed(ids)
                if sid not in self._settled and self._by_id[sid].irreversible
            )
            skipped = tuple(
                sid for sid in reversed(ids)
                if sid not in self._settled
                and (self._by_id[sid].irreversible
                     or (halted_index >= 0 and ids.index(sid) <= halted_index))
            )
            pending = ()
            return self._result(
                RollbackOutcome.PARTIAL, reverted, skipped, pending,
                REASON_STOPPED_ON_ERROR,
                {"count": len(reverted), "steps": _render_ids(reverted),
                 "skipped": _render_ids(skipped),
                 "step": self._halted_at, "error": self._error or ""},
                asked=ids,
                blocked=blocked,
                stopped_at=self._halted_at, error=self._error,
            )
        irreversible = tuple(
            sid for sid in reversed(ids)
            if sid not in self._settled and self._by_id[sid].irreversible
        )
        pending = tuple(
            sid for sid in reversed(ids)
            if sid not in self._settled and not self._by_id[sid].irreversible
        )
        if irreversible:
            return self._result(
                RollbackOutcome.PARTIAL, reverted, irreversible, pending,
                REASON_IRREVERSIBLE_SKIPPED,
                {"count": len(reverted), "steps": _render_ids(reverted),
                 "skipped": _render_ids(irreversible)},
                asked=ids,
                blocked=irreversible,
            )
        if pending:
            return self._result(
                RollbackOutcome.PARTIAL, reverted, (), pending, REASON_PENDING,
                {"count": len(reverted), "steps": _render_ids(reverted),
                 "pending_count": len(pending), "pending": _render_ids(pending)},
                asked=ids,
            )
        if not reverted:
            return self._result(RollbackOutcome.NONE, (), (), (),
                                REASON_NOTHING_EXECUTED, {"steps": ""}, asked=ids)
        return self._result(
            RollbackOutcome.FULL, reverted, (), (), REASON_FULLY_REVERTED,
            {"count": len(reverted), "steps": _render_ids(reverted)},
            asked=ids,
        )

    # ── 内部 ──────────────────────────────────────────────────────
    def _next_expected(self, ids: Tuple[int, ...]) -> Optional[int]:
        for sid in reversed(ids):
            if sid in self._settled:
                continue
            if self._by_id[sid].irreversible:
                continue
            return sid
        return None

    def _plan(self, outcome: RollbackOutcome, reason: str, params: Dict[str, Any],
              to_revert: Tuple[int, ...] = (),
              irreversible_steps: Tuple[int, ...] = (),
              already_settled: Tuple[int, ...] = (),
              halted_at: Optional[int] = None) -> RollbackPlanResult:
        return RollbackPlanResult(
            outcome=outcome,
            to_revert=to_revert,
            irreversible_steps=irreversible_steps,
            already_settled=already_settled,
            halted_at=halted_at,
            reason_code=reason,
            message_key=RESULT_MESSAGE_KEYS[reason],
            message_params=params,
        )

    def _result(self, outcome: RollbackOutcome, reverted: Tuple[int, ...],
                skipped: Tuple[int, ...], pending: Tuple[int, ...],
                reason: str, params: Dict[str, Any],
                asked: Tuple[int, ...] = (),
                blocked: Tuple[int, ...] = (),
                stopped_at: Optional[int] = None,
                error: Optional[str] = None) -> RollbackResult:
        return RollbackResult(
            outcome=outcome,
            reverted_steps=reverted,
            skipped_steps=skipped,
            blocked_steps=blocked,
            pending_steps=pending,
            asked_steps=asked,
            stopped_at=stopped_at,
            error=error,
            reason_code=reason,
            message_key=RESULT_MESSAGE_KEYS[reason],
            message_params=params,
        )

    def _normalise_executed(self, executed: Any) -> Tuple[int, ...]:
        """校验 ``executed`` 并按**声明顺序**返回步骤号元组。

        字符串/字节串先被拒绝：它们可迭代，但迭代出来的是字符。返回顺序锚定
        ``self._steps``，与传入顺序无关——这是「逆序」不依赖输入顺序的关键。
        """
        if executed is None:
            return ()
        if isinstance(executed, (str, bytes, bytearray)):
            raise RollbackPlanError("invalid_executed", ERROR_INVALID_EXECUTED,
                                    value=_render_value(executed))
        try:
            raw = list(executed)
        except TypeError:
            raise RollbackPlanError("invalid_executed", ERROR_INVALID_EXECUTED,
                                    value=_render_value(executed)) from None
        seen = set()
        for item in raw:
            if isinstance(item, bool) or not isinstance(item, int):
                raise RollbackPlanError("invalid_executed", ERROR_INVALID_EXECUTED,
                                        value=_render_value(item))
            if item not in self._by_id:
                raise UnknownStepError(step=item)
            seen.add(item)
        return tuple(item.step_id for item in self._steps if item.step_id in seen)

    def _validate(self, steps: Iterable[Step]) -> Tuple[Step, ...]:
        if steps is None:
            return ()
        try:
            raw = list(steps)
        except TypeError:
            raise _invalid_step("steps", steps) from None
        seen = set()
        previous = 0
        for item in raw:
            if not isinstance(item, Step):
                raise _invalid_step("steps", type(item).__name__)
            if item.step_id in seen:
                raise RollbackPlanError("duplicate_step", ERROR_DUPLICATE_STEP,
                                        step=item.step_id)
            if item.step_id <= previous:
                raise _invalid_step("step_id", item.step_id)
            if item.irreversible is None:
                raise UndeclaredReversibilityError(step=item.step_id)
            seen.add(item.step_id)
            previous = item.step_id
        if raw and raw[0].step_id != 1:
            raise _invalid_step("step_id", raw[0].step_id)
        return tuple(raw)


def format_message(msg_key: str, lang: str = DEFAULT_LANG, **params: Any) -> str:
    """从 :data:`I18N_ENTRIES` 渲染一条词条（本模块唯一的「出文案」出口）。

    第一个形参故意叫 ``msg_key`` 而不是 ``key``：调用方常把占位符展开成关键字
    参数，若其中一个占位符叫 ``key``，形参同名会触发
    ``TypeError: got multiple values for argument 'key'``。

    找不到词条时原样返回 ``msg_key``（机器码，不是自然语言）；找不到语种时
    回退 ``zh``；格式化失败时返回模板本身，不做英文兜底。
    """
    if not isinstance(msg_key, str):
        return ""
    entry = I18N_ENTRIES.get(msg_key)
    if entry is None:
        return msg_key
    template = entry.get(lang) or entry.get(DEFAULT_LANG) or msg_key
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*.py）────────
#: 本批不改语种文件；key 与 ``MESSAGE_KEYS`` 一一对应，占位符跨语种一致。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    PLAN_FULL: {
        "zh": "{count} 步全部可逆，按 {steps} 逆序执行",
        "en": "All {count} step(s) are reversible; run them in reverse order: {steps}",
        "ja": "{count} ステップはすべて可逆です。{steps} の逆順で実行してください",
        "ko": "{count}개 단계가 모두 되돌릴 수 있습니다. {steps} 역순으로 실행하세요",
        "es": "Los {count} pasos son reversibles; ejecútalos en orden inverso: {steps}",
        "fr": "Les {count} étapes sont réversibles ; exécutez-les dans l'ordre inverse : {steps}",
        "de": "Alle {count} Schritte sind umkehrbar; in umgekehrter Reihenfolge ausführen: {steps}",
        "ru": "Все шаги ({count}) обратимы; выполняйте в обратном порядке: {steps}",
        "pt": "Os {count} passos são reversíveis; execute na ordem inversa: {steps}",
        "zh-TW": "{count} 步全部可逆，按 {steps} 逆序執行",
    },
    PLAN_PARTIAL: {
        "zh": "{count} 步可撤（{steps}），另有 {blocked_count} 步不可逆（{blocked}）需人工介入",
        "en": "{count} step(s) can be undone ({steps}); {blocked_count} irreversible step(s) ({blocked}) need manual recovery",
        "ja": "{count} ステップ（{steps}）は取り消せます。別に {blocked_count} ステップ（{blocked}）は不可逆で、手動対応が必要です",
        "ko": "{count}개 단계({steps})는 되돌릴 수 있습니다. 별도로 {blocked_count}개 단계({blocked})는 되돌릴 수 없어 수동 복구가 필요합니다",
        "es": "Se pueden deshacer {count} paso(s) ({steps}); {blocked_count} paso(s) irreversibles ({blocked}) requieren intervención manual",
        "fr": "{count} étape(s) peuvent être annulées ({steps}) ; {blocked_count} étape(s) irréversibles ({blocked}) exigent une reprise manuelle",
        "de": "{count} Schritt(e) können rückgängig gemacht werden ({steps}); {blocked_count} nicht umkehrbare(r) Schritt(e) ({blocked}) brauchen manuelle Nacharbeit",
        "ru": "Можно откатить шагов: {count} ({steps}); ещё {blocked_count} необратимых шагов ({blocked}) требуют ручного вмешательства",
        "pt": "{count} passo(s) podem ser desfeitos ({steps}); {blocked_count} passo(s) irreversíveis ({blocked}) exigem ação manual",
        "zh-TW": "{count} 步可撤（{steps}），另有 {blocked_count} 步不可逆（{blocked}）需人工介入",
    },
    PLAN_HALTED: {
        "zh": "计划已在第 {step} 步失败后停手（{error}），不再派发新的回滚步骤",
        "en": "The plan halted after step {step} failed ({error}); no further rollback steps will be issued",
        "ja": "ステップ {step} の失敗（{error}）で計画は停止しました。以降のロールバック手順は発行されません",
        "ko": "{step}단계 실패({error})로 계획이 중단되었습니다. 더 이상 롤백 단계를 발행하지 않습니다",
        "es": "El plan se detuvo tras fallar el paso {step} ({error}); no se emitirán más pasos de reversión",
        "fr": "Le plan s'est arrêté après l'échec de l'étape {step} ({error}) ; aucune étape d'annulation supplémentaire ne sera émise",
        "de": "Der Plan wurde nach Fehler in Schritt {step} gestoppt ({error}); es werden keine weiteren Rollback-Schritte ausgegeben",
        "ru": "План остановлен после ошибки на шаге {step} ({error}); дальнейшие шаги отката не выдаются",
        "pt": "O plano parou após falha no passo {step} ({error}); nenhum outro passo de reversão será emitido",
        "zh-TW": "計畫已在第 {step} 步失敗後停手（{error}），不再派發新的回滾步驟",
    },
    RESULT_FULL: {
        "zh": "已回滚 {count} 步（{steps}），全部可逆",
        "en": "Rolled back {count} step(s) ({steps}); all were reversible",
        "ja": "{count} ステップ（{steps}）をロールバックしました。すべて可逆でした",
        "ko": "{count}개 단계({steps})를 롤백했습니다. 모두 되돌릴 수 있었습니다",
        "es": "Se revirtieron {count} paso(s) ({steps}); todos eran reversibles",
        "fr": "{count} étape(s) annulée(s) ({steps}) ; toutes étaient réversibles",
        "de": "{count} Schritt(e) zurückgerollt ({steps}); alle waren umkehrbar",
        "ru": "Откатано шагов: {count} ({steps}); все были обратимы",
        "pt": "Foram revertidos {count} passo(s) ({steps}); todos eram reversíveis",
        "zh-TW": "已回滾 {count} 步（{steps}），全部可逆",
    },
    RESULT_PARTIAL_IRREVERSIBLE: {
        "zh": "已回滚 {count} 步（{steps}），跳过不可逆步骤 {skipped}",
        "en": "Rolled back {count} step(s) ({steps}); skipped irreversible step(s) {skipped}",
        "ja": "{count} ステップ（{steps}）をロールバックしました。不可逆ステップ {skipped} はスキップしました",
        "ko": "{count}개 단계({steps})를 롤백했습니다. 되돌릴 수 없는 단계 {skipped}는 건너뛰었습니다",
        "es": "Se revirtieron {count} paso(s) ({steps}); se omitieron los pasos irreversibles {skipped}",
        "fr": "{count} étape(s) annulée(s) ({steps}) ; étapes irréversibles ignorées : {skipped}",
        "de": "{count} Schritt(e) zurückgerollt ({steps}); nicht umkehrbare Schritte übersprungen: {skipped}",
        "ru": "Откатано шагов: {count} ({steps}); необратимые шаги {skipped} пропущены",
        "pt": "Foram revertidos {count} passo(s) ({steps}); passos irreversíveis {skipped} foram ignorados",
        "zh-TW": "已回滾 {count} 步（{steps}），跳過不可逆步驟 {skipped}",
    },
    RESULT_PARTIAL_STOPPED: {
        "zh": "回滚在第 {step} 步失败（{error}）后停手，已回滚 {count} 步（{steps}），未回滚 {skipped}",
        "en": "Rollback stopped after step {step} failed ({error}); {count} step(s) reverted ({steps}), not reverted: {skipped}",
        "ja": "ステップ {step} の失敗（{error}）でロールバックを停止しました。{count} ステップ（{steps}）をロールバック済み、未処理 {skipped}",
        "ko": "{step}단계 실패({error}) 후 롤백을 중단했습니다. {count}개 단계({steps}) 롤백 완료, 미처리 {skipped}",
        "es": "La reversión se detuvo tras fallar el paso {step} ({error}); {count} paso(s) revertidos ({steps}), sin revertir: {skipped}",
        "fr": "Annulation arrêtée après l'échec de l'étape {step} ({error}) ; {count} étape(s) annulée(s) ({steps}), non annulées : {skipped}",
        "de": "Rollback nach Fehler in Schritt {step} gestoppt ({error}); {count} Schritt(e) zurückgerollt ({steps}), nicht zurückgerollt: {skipped}",
        "ru": "Откат остановлен после ошибки на шаге {step} ({error}); откатано шагов: {count} ({steps}), не откатано: {skipped}",
        "pt": "A reversão parou após falha no passo {step} ({error}); {count} passo(s) revertidos ({steps}), não revertidos: {skipped}",
        "zh-TW": "回滾在第 {step} 步失敗（{error}）後停手，已回滾 {count} 步（{steps}），未回滾 {skipped}",
    },
    RESULT_PARTIAL_PENDING: {
        "zh": "已回滚 {count} 步（{steps}），还有 {pending_count} 步待处理（{pending}）",
        "en": "{count} step(s) reverted ({steps}); {pending_count} step(s) still pending ({pending})",
        "ja": "{count} ステップ（{steps}）をロールバック済み。残り {pending_count} ステップ（{pending}）が未処理です",
        "ko": "{count}개 단계({steps}) 롤백 완료. 아직 {pending_count}개 단계({pending})가 남아 있습니다",
        "es": "Se revirtieron {count} paso(s) ({steps}); quedan {pending_count} paso(s) pendientes ({pending})",
        "fr": "{count} étape(s) annulée(s) ({steps}) ; {pending_count} étape(s) encore en attente ({pending})",
        "de": "{count} Schritt(e) zurückgerollt ({steps}); {pending_count} Schritt(e) noch offen ({pending})",
        "ru": "Откатано шагов: {count} ({steps}); осталось {pending_count} ({pending})",
        "pt": "{count} passo(s) revertidos ({steps}); {pending_count} passo(s) ainda pendentes ({pending})",
        "zh-TW": "已回滾 {count} 步（{steps}），還有 {pending_count} 步待處理（{pending}）",
    },
    RESULT_NONE_NOTHING: {
        "zh": "没有已执行的步骤，无需回滚",
        "en": "No step was executed, so nothing needs to be rolled back",
        "ja": "実行済みのステップがないため、ロールバックは不要です",
        "ko": "실행된 단계가 없어 롤백할 것이 없습니다",
        "es": "No se ejecutó ningún paso, así que no hay nada que revertir",
        "fr": "Aucune étape n'a été exécutée : rien à annuler",
        "de": "Es wurde kein Schritt ausgeführt; nichts zurückzurollen",
        "ru": "Ни один шаг не выполнялся — откатывать нечего",
        "pt": "Nenhum passo foi executado; não há nada a reverter",
        "zh-TW": "沒有已執行的步驟，無需回滾",
    },
    RESULT_NONE_ALREADY: {
        "zh": "步骤 {steps} 先前已回滚，本次未重复执行逆操作",
        "en": "Step(s) {steps} were already rolled back; no inverse was run again",
        "ja": "ステップ {steps} はロールバック済みです。逆操作は再実行していません",
        "ko": "{steps}단계는 이미 롤백되었습니다. 역작업을 다시 실행하지 않았습니다",
        "es": "Los pasos {steps} ya se habían revertido; no se repitió ninguna operación inversa",
        "fr": "Les étapes {steps} étaient déjà annulées ; aucune opération inverse n'a été rejouée",
        "de": "Schritt(e) {steps} waren bereits zurückgerollt; keine Umkehroperation wurde erneut ausgeführt",
        "ru": "Шаги {steps} уже были откачены; обратные операции повторно не выполнялись",
        "pt": "Os passos {steps} já haviam sido revertidos; nenhuma operação inversa foi executada novamente",
        "zh-TW": "步驟 {steps} 先前已回滾，本次未重複執行逆操作",
    },
    ERROR_GENERIC: {
        "zh": "回滚计划错误：{detail}",
        "en": "Rollback plan error: {detail}",
        "ja": "ロールバック計画のエラー: {detail}",
        "ko": "롤백 계획 오류: {detail}",
        "es": "Error del plan de reversión: {detail}",
        "fr": "Erreur du plan d'annulation : {detail}",
        "de": "Fehler im Rollback-Plan: {detail}",
        "ru": "Ошибка плана отката: {detail}",
        "pt": "Erro no plano de reversão: {detail}",
        "zh-TW": "回滾計畫錯誤：{detail}",
    },
    ERROR_UNDECLARED: {
        "zh": "第 {step} 步没有声明是否可逆（irreversible=None）；请明确写 True 或 False，未声明不会被当作可逆",
        "en": "Step {step} does not declare reversibility (irreversible=None); write True or False explicitly — undeclared is never treated as reversible",
        "ja": "ステップ {step} は可逆性を宣言していません（irreversible=None）。True か False を明示してください。未宣言は可逆として扱いません",
        "ko": "{step}단계가 되돌림 가능 여부를 선언하지 않았습니다(irreversible=None). True 또는 False를 명시하세요. 미선언은 되돌릴 수 있는 것으로 간주하지 않습니다",
        "es": "El paso {step} no declara si es reversible (irreversible=None); escribe True o False explícitamente: lo no declarado nunca se trata como reversible",
        "fr": "L'étape {step} ne déclare pas sa réversibilité (irreversible=None) ; écrivez True ou False explicitement — non déclaré n'est jamais considéré comme réversible",
        "de": "Schritt {step} deklariert seine Umkehrbarkeit nicht (irreversible=None); schreibe True oder False ausdrücklich — nicht deklariert gilt nie als umkehrbar",
        "ru": "Шаг {step} не объявляет обратимость (irreversible=None); укажите True или False явно — необъявленное не считается обратимым",
        "pt": "O passo {step} não declara se é reversível (irreversible=None); escreva True ou False explicitamente — o não declarado nunca é tratado como reversível",
        "zh-TW": "第 {step} 步沒有宣告是否可逆（irreversible=None）；請明確寫 True 或 False，未宣告不會被當作可逆",
    },
    ERROR_UNKNOWN_STEP: {
        "zh": "已执行集合里出现计划中不存在的步骤 {step}",
        "en": "The executed set contains step {step}, which is not in this plan",
        "ja": "実行済み集合に、この計画に存在しないステップ {step} があります",
        "ko": "실행 집합에 이 계획에 없는 단계 {step}이(가) 있습니다",
        "es": "El conjunto ejecutado contiene el paso {step}, que no está en este plan",
        "fr": "L'ensemble exécuté contient l'étape {step}, absente de ce plan",
        "de": "Die ausgeführte Menge enthält Schritt {step}, der nicht in diesem Plan ist",
        "ru": "Во множестве выполненных есть шаг {step}, которого нет в этом плане",
        "pt": "O conjunto executado contém o passo {step}, que não existe neste plano",
        "zh-TW": "已執行集合裡出現計畫中不存在的步驟 {step}",
    },
    ERROR_DUPLICATE_STEP: {
        "zh": "步骤号 {step} 重复出现；step_id 必须唯一",
        "en": "Step id {step} appears more than once; step_id must be unique",
        "ja": "ステップ番号 {step} が重複しています。step_id は一意でなければなりません",
        "ko": "단계 번호 {step}이(가) 중복되었습니다. step_id는 고유해야 합니다",
        "es": "El id de paso {step} aparece más de una vez; step_id debe ser único",
        "fr": "L'identifiant d'étape {step} apparaît plusieurs fois ; step_id doit être unique",
        "de": "Schritt-ID {step} kommt mehrfach vor; step_id muss eindeutig sein",
        "ru": "Идентификатор шага {step} повторяется; step_id должен быть уникальным",
        "pt": "O id do passo {step} aparece mais de uma vez; step_id deve ser único",
        "zh-TW": "步驟號 {step} 重複出現；step_id 必須唯一",
    },
    ERROR_INVALID_STEP: {
        "zh": "步骤字段 {field} 非法：{value}",
        "en": "Step field {field} is invalid: {value}",
        "ja": "ステップの項目 {field} が不正です: {value}",
        "ko": "단계 필드 {field}이(가) 잘못되었습니다: {value}",
        "es": "El campo {field} del paso no es válido: {value}",
        "fr": "Le champ {field} de l'étape est invalide : {value}",
        "de": "Das Schrittfeld {field} ist ungültig: {value}",
        "ru": "Поле шага {field} недопустимо: {value}",
        "pt": "O campo {field} do passo é inválido: {value}",
        "zh-TW": "步驟欄位 {field} 非法：{value}",
    },
    ERROR_INVALID_EXECUTED: {
        "zh": "executed 里的元素 {value} 不是合法的步骤号",
        "en": "Element {value} in executed is not a valid step id",
        "ja": "executed の要素 {value} は有効なステップ番号ではありません",
        "ko": "executed의 요소 {value}은(는) 올바른 단계 번호가 아닙니다",
        "es": "El elemento {value} de executed no es un id de paso válido",
        "fr": "L'élément {value} de executed n'est pas un identifiant d'étape valide",
        "de": "Element {value} in executed ist keine gültige Schritt-ID",
        "ru": "Элемент {value} в executed не является допустимым номером шага",
        "pt": "O elemento {value} em executed não é um id de passo válido",
        "zh-TW": "executed 裡的元素 {value} 不是合法的步驟號",
    },
    ERROR_DUPLICATE_SETTLE: {
        "zh": "步骤 {step} 已经处置过，不能重复回报",
        "en": "Step {step} has already been settled; it cannot be reported again",
        "ja": "ステップ {step} はすでに処理済みです。再度の報告はできません",
        "ko": "{step}단계는 이미 처리되었습니다. 다시 보고할 수 없습니다",
        "es": "El paso {step} ya fue liquidado; no puede informarse de nuevo",
        "fr": "L'étape {step} a déjà été traitée ; elle ne peut pas être signalée à nouveau",
        "de": "Schritt {step} wurde bereits verbucht; er kann nicht erneut gemeldet werden",
        "ru": "Шаг {step} уже учтён; повторно сообщить о нём нельзя",
        "pt": "O passo {step} já foi liquidado; não pode ser informado novamente",
        "zh-TW": "步驟 {step} 已經處置過，不能重複回報",
    },
    ERROR_HALTED_PLAN: {
        "zh": "计划已在第 {step} 步停手，拒绝继续回报",
        "en": "The plan already halted at step {step}; further reports are refused",
        "ja": "計画はステップ {step} で停止済みです。以降の報告は拒否されます",
        "ko": "{step}단계에서 계획이 중단되었습니다. 추가 보고는 거부됩니다",
        "es": "El plan ya se detuvo en el paso {step}; se rechazan más informes",
        "fr": "Le plan s'est déjà arrêté à l'étape {step} ; tout autre rapport est refusé",
        "de": "Der Plan wurde bereits bei Schritt {step} gestoppt; weitere Meldungen werden abgelehnt",
        "ru": "План уже остановлен на шаге {step}; дальнейшие отчёты отклоняются",
        "pt": "O plano já parou no passo {step}; novos relatos são recusados",
        "zh-TW": "計畫已在第 {step} 步停手，拒絕繼續回報",
    },
    ERROR_NOT_REVERSIBLE: {
        "zh": "步骤 {step} 标为不可逆，不能作为可逆步骤回报",
        "en": "Step {step} is marked irreversible and cannot be reported as a reversible step",
        "ja": "ステップ {step} は不可逆と宣言されているため、可逆ステップとして報告できません",
        "ko": "{step}단계는 되돌릴 수 없음으로 선언되어 되돌림 단계로 보고할 수 없습니다",
        "es": "El paso {step} está marcado como irreversible y no puede informarse como paso reversible",
        "fr": "L'étape {step} est marquée irréversible et ne peut pas être signalée comme étape réversible",
        "de": "Schritt {step} ist als nicht umkehrbar markiert und kann nicht als umkehrbarer Schritt gemeldet werden",
        "ru": "Шаг {step} помечен как необратимый и не может быть отчитан как обратимый",
        "pt": "O passo {step} está marcado como irreversível e não pode ser informado como passo reversível",
        "zh-TW": "步驟 {step} 標為不可逆，不能作為可逆步驟回報",
    },
    ERROR_NOT_EXECUTED: {
        "zh": "步骤 {step} 不在已执行集合里，不能回报它的结果",
        "en": "Step {step} is not in the executed set, so its result cannot be reported",
        "ja": "ステップ {step} は実行済み集合にないため、その結果は報告できません",
        "ko": "{step}단계는 실행 집합에 없으므로 그 결과를 보고할 수 없습니다",
        "es": "El paso {step} no está en el conjunto ejecutado, así que no puede informarse su resultado",
        "fr": "L'étape {step} ne figure pas dans l'ensemble exécuté ; son résultat ne peut pas être signalé",
        "de": "Schritt {step} ist nicht in der ausgeführten Menge; sein Ergebnis kann nicht gemeldet werden",
        "ru": "Шага {step} нет во множестве выполненных; сообщить его результат нельзя",
        "pt": "O passo {step} não está no conjunto executado; seu resultado não pode ser informado",
        "zh-TW": "步驟 {step} 不在已執行集合裡，不能回報它的結果",
    },
    ERROR_OUT_OF_ORDER: {
        "zh": "回报顺序错误：应先处置第 {expected} 步，得到的是第 {step} 步",
        "en": "Report out of order: step {expected} should be settled first, but step {step} was reported",
        "ja": "報告順序が不正です。先にステップ {expected} を処理すべきですが、ステップ {step} が報告されました",
        "ko": "보고 순서가 잘못되었습니다. 먼저 {expected}단계를 처리해야 하지만 {step}단계가 보고되었습니다",
        "es": "Informe fuera de orden: primero debía liquidarse el paso {expected}, pero se informó el paso {step}",
        "fr": "Rapport hors séquence : l'étape {expected} devait être traitée d'abord, mais l'étape {step} a été signalée",
        "de": "Meldung in falscher Reihenfolge: zuerst müsste Schritt {expected} verbucht werden, gemeldet wurde Schritt {step}",
        "ru": "Нарушен порядок отчётов: сначала должен быть шаг {expected}, а сообщено о шаге {step}",
        "pt": "Relato fora de ordem: o passo {expected} deveria ser liquidado primeiro, mas o passo {step} foi informado",
        "zh-TW": "回報順序錯誤：應先處置第 {expected} 步，得到的是第 {step} 步",
    },
}
