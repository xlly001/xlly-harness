# -*- coding: utf-8 -*-
"""审批票据：把「人点了同意」变成一枚有作用域、有次数、有期限、可撤销的票据。

定位
----
纯内存、纯标准库的**库**。高危工具（``rm -rf``、改权限、对外请求、花钱）
在执行前必须先向 :class:`ApprovalTicketStore` 换取一次 ``consume``。本模块
不落盘、不联网、不读时钟、不判断操作系统（四端同一份代码），也不认识任何
具体工具——它只回答「这枚票据此刻能不能兑现一次」。

为什么不要布尔
--------------
旧实现是「挂起 + 等一个 True」。真跑起来会踩四个坑，本模块逐条堵：

1. **同意一次被重复使用**：票据是**一次性**的，``consume`` 成功即作废；
2. **同意 A 工具却放行了 B**：票据绑定 ``tool_name`` + 参数指纹，作用域
   不匹配**拒绝兑现**，且不改票据状态；
3. **票据过期后仍被兑现**：有期限，超时即 ``EXPIRED``；
4. **撤销后旧票据复活**：撤销不可逆，旧 ID 永不复活，重新审批必须是新 ID。

五态与固定判定顺序（规格，不是实现细节）
----------------------------------------
:class:`TicketState` 有五个显式取值，**没有一个用 ``None`` 兼任**：

* ``TICKET_VALID``：作用域与期限都满足，尚可兑现一次；
* ``TICKET_EXPIRED``：发过，但已过期限；
* ``TICKET_CONSUMED``：发过，且已经被兑现（一次性用完）；
* ``TICKET_REVOKED``：发过，且已被撤销；
* ``TICKET_UNKNOWN``：**这个 ID 本库从未签发过**。

后两者必须分开：``UNKNOWN`` 是「我没发过这张票」，``EXPIRED`` 是「发过但
超时了」。排查时前者指向伪造/串号/别的 store 实例，后者指向审批链路太慢，
是两条完全不同的线索，绝不能合并成一个「不可用」。

判定顺序**固定**为：

    CONSUMED  →  REVOKED  →  EXPIRED  →  VALID

即 ``CONSUMED`` 优先于 ``EXPIRED``。理由：票据在到期前被用掉是**事实**，
时间到点只是**条件**；用「后来过期了」去掩盖「已经用掉了」，会让审计看到
「过期」而看不到「重复兑现」。顺序写死在 :meth:`Ticket.state_at` 与
:meth:`ApprovalTicketStore.lookup` 共用的同一条判定里，并有专门的断言：
先用掉、后过期，仍报 ``CONSUMED``。

``REVOKED`` 排在 ``EXPIRED`` 之前同理：撤销是人的显式动作，一旦发生就压过
被动的时间流逝（撤销一张已过期的票，之后也报 ``REVOKED``）。

接口返回值的口径（操作视图 vs 状态视图）
----------------------------------------
``consume`` / ``revoke`` 返回的是**本次操作结论**（operation view）；
``lookup`` 返回的才是**票据当前状态**（state view）。两者共用
:class:`TicketState` 枚举，但语义不同，**不能混用**：

* ``consume`` 成功返回 ``TICKET_VALID``——「这次可以执行」，同时票据**已
  经**作废；之后同 ID 的 ``lookup`` / ``consume`` 一律得到 ``CONSUMED``。
  成功不返回 ``CONSUMED``，否则调用方无法区分「刚兑现成功」与「重复兑现」。
  反过来说，``consume(...) == TICKET_CONSUMED`` 的含义是「**重复兑现，不可
  执行**」，不是「兑现成功」——写成 ``if consume(...) == CONSUMED: raise
  AlreadyUsed()`` 永远不成立。
* ``revoke`` 成功返回 ``TICKET_REVOKED``——「撤销已生效」，之后 ``lookup``
  恒为 ``REVOKED``；重复撤销仍返回 ``REVOKED``；对已兑现票返回 ``CONSUMED``
  且不记账（见下节）。**返回值必须与 ``lookup`` 一致**：不允许出现
  「``revoke`` 返回 ``EXPIRED``、``lookup`` 却报 ``REVOKED``」这种前后矛盾
  ——返回值与状态打架比两边都错更糟，调用方会据此判断「撤销没生效」。

作用域指纹（为什么不是 ``hash()``）
-----------------------------------
``args_fingerprint(args)`` = ``sha256(规范化参数)`` 的十六进制摘要。
**禁止**内置 ``hash()``：``PYTHONHASHSEED`` 一变，同一份参数得到不同指纹，
票据就永远对不上（跨进程、跨重启必然踩）。``sha256`` 的输入是稳定文本，
两种 ``PYTHONHASHSEED`` 子进程下逐字节一致（有测试）。

规范化（:func:`normalize_args`）覆盖嵌套 dict/list 与键顺序：

1. 映射键排序，与插入顺序无关；
2. 字符串带长度前缀（``str:<len>:<text>``），避免分隔符拼接歧义；
3. 浮点用 ``repr``（``1.0`` 与 ``1.00`` 同指纹）；
4. **类型带标签**：``1`` / ``True`` / ``"1"`` 分别编码为
   ``int:1`` / ``bool:1`` / ``str:1:1``，三者指纹互不相同
   （Python 里 ``1 == True``，本项目已在这上面被咬过两次）；
5. 元组按 JSON 语义视作列表；环引用、非字符串映射键、NaN/Inf、不支持
   的类型**显式报错**，不做 ``str()`` 静默降级（降级会让不同对象撞指纹）。

本模块**不**复用 ``tool_result_cache.normalize_args``：票据指纹是安全边界，
缓存模块改自己的键编码时不该悄悄改变审批票据的等价类。

时间
----
**不读时钟**：本模块不 import ``time``。所有 ``now`` 由调用方传入且**必填**，
缺失或非法（``bool`` / 非数值 / NaN / Inf）抛 :class:`TicketClockError`
——结构化错误，不是 Python 的 ``TypeError``。票据的 ``expires_at`` 由
``issue`` 时的 ``now + ttl_s`` 算出。

撤销不可逆与「不回收」的前提
----------------------------
条目**永不删除**（没有 purge / sweep）：票据 ID 一旦发出就永久留在库里，
因此 ``revoke`` 之后的重签发只能拿到新 ID，旧 ID 不会因为「条目被清掉 →
随机串撞回同一 ID」而复活。

**这一承诺与「短生命周期」不可拆开**：本库不做回收，条目随签发次数线性
增长；因此**每个实例的生命周期必须限定在一次审批会话内，会话结束即丢弃，
不得跨会话或长期驻留复用**。量级为实测，口径是
``json.dumps([dataclasses.asdict(t) for t in store._tickets.values()],
ensure_ascii=False)``（不新增 ``dumps()`` 公开 API）：100 条同构票据
（``run_shell`` + ``{"cmd": "ls", "cwd": "/tmp"}``、``ttl_s=300``）序列化后
共 24992 字节，**单条约 250 字节**；按实测单条外推，10 万次签发约 25 MB
（24992 × 1000），且永不释放。

ID 方案的适用范围
-----------------
ID 形如 ``tk-<进程内序号>-<secrets.token_hex(16)>``，**依赖进程内唯一**：
序号在进程重启后会重用。一旦引入落盘或跨进程共享，序号段会碰撞，必须改为
纯随机（去掉序号段）。随机段保证不可猜，不可猜即不可冒领。

撤销对已兑现票是 **no-op，且不产生任何审计事件**：钱已经花了，撤销没有
意义；记了也改变不了 ``CONSUMED`` 的最高优先级，只会在审计里留下两个终态。
审计侧不要把「调用过 ``revoke`` 却没有记录」误判成系统吞事件。

线程安全：所有状态读写都在同一把 ``threading.Lock`` 内完成。``consume`` 的
「读票据 → 判状态 → 比作用域 → 写回收」四步在同一次 ``with self._lock``
内完成，不是靠 GIL 的单步原子性（``dict`` 单次操作原子，三步复合不是）。

零第三方依赖，纯标准库。本批仅 Windows 实跑；代码无平台分支。
"""
from __future__ import annotations

import hashlib
import math
import secrets
import threading
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any, Dict, List, Optional, Union

__all__ = [
    "SCHEMA",
    "DEFAULT_TTL_S",
    "MESSAGE_KEYS",
    "I18N_LANGS",
    "I18N_ENTRIES",
    "TICKET_VALID",
    "TICKET_EXPIRED",
    "TICKET_CONSUMED",
    "TICKET_REVOKED",
    "TICKET_UNKNOWN",
    "TICKET_STATES",
    "TicketState",
    "Ticket",
    "ApprovalTicketStore",
    "ApprovalTicketError",
    "TicketClockError",
    "TicketConfigError",
    "TicketScopeError",
    "normalize_args",
    "args_fingerprint",
    "format_message",
]

#: 票据口径标识（进快照/日志自证，不参与指纹）。
SCHEMA = "xlly.approval_ticket/1"

#: 默认期限（秒）。票据**必须**有期限，因此不允许 ``<= 0``。
DEFAULT_TTL_S = 300.0

#: 面向用户文本的 i18n key（代码只交 key，不在此处写语种文本）。
MESSAGE_KEYS = {
    "now": "core.approval_ticket.error.now",
    "config": "core.approval_ticket.error.config",
    "tool_name": "core.approval_ticket.error.tool_name",
    "ticket_id": "core.approval_ticket.error.ticket_id",
    "args_type": "core.approval_ticket.error.args_type",
    "args_value": "core.approval_ticket.error.args_value",
    "cycle": "core.approval_ticket.error.cycle",
    "non_finite": "core.approval_ticket.error.non_finite",
    "scope": "core.approval_ticket.error.scope",
}

#: 预设语种；与 ``xlly_harness/i18n.py`` 的 ``LANGS`` 同序（测试会校验）。
I18N_LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

#: 「调用方没有传 now」的哨兵；与 ``None`` 区分（``None`` 同样是非法 now）。
_NOW_MISSING = object()


# ── 五态 ──────────────────────────────────────────────────────────

class TicketState(str, Enum):
    """票据的五种可观测状态；``UNKNOWN`` 只表示「本库没发过这张票」。"""

    VALID = "valid"
    EXPIRED = "expired"
    CONSUMED = "consumed"
    REVOKED = "revoked"
    UNKNOWN = "unknown"


#: 模块级常量：调用方与断言直接引用，避免手写字符串漂移。
TICKET_VALID = TicketState.VALID
TICKET_EXPIRED = TicketState.EXPIRED
TICKET_CONSUMED = TicketState.CONSUMED
TICKET_REVOKED = TicketState.REVOKED
TICKET_UNKNOWN = TicketState.UNKNOWN

#: 五态全集；顺序按「判定优先级」排（``UNKNOWN`` 与票据字段无关，不参与）。
TICKET_STATES = (
    TICKET_VALID,
    TICKET_EXPIRED,
    TICKET_CONSUMED,
    TICKET_REVOKED,
    TICKET_UNKNOWN,
)

#: 固定判定顺序（见模块 docstring）；只写一次，判定函数照此实现。
STATE_PRECEDENCE = (
    TICKET_CONSUMED,
    TICKET_REVOKED,
    TICKET_EXPIRED,
    TICKET_VALID,
)


# ── 异常 ──────────────────────────────────────────────────────────

class ApprovalTicketError(ValueError):
    """票据错误基类（非法时间 / 非法配置 / 作用域不匹配）。"""


class TicketClockError(ApprovalTicketError):
    """``now`` 缺失或非法；本模块永不自己读时钟。"""


class TicketConfigError(ApprovalTicketError):
    """构造或调用参数非法（TTL、工具名、票据 ID、参数结构）。"""


class TicketScopeError(ApprovalTicketError):
    """票据有效，但作用域（工具名 + 参数指纹）与本次调用不匹配。"""


def _config_error(field: str, value: Any, expectation: str) -> TicketConfigError:
    """构造配置类错误；文本只走 i18n key + 参数。"""
    return TicketConfigError(format_message(
        MESSAGE_KEYS["config"],
        field=field, value=repr(value), expectation=expectation))


def _check_now(now: Any) -> float:
    """``now`` 必填校验；不做「取当前时间」兜底（本模块不读时钟）。"""
    if now is _NOW_MISSING:
        raise TicketClockError(format_message(
            MESSAGE_KEYS["now"], value="<missing>"))
    if isinstance(now, bool) or not isinstance(now, (int, float)):
        raise TicketClockError(format_message(
            MESSAGE_KEYS["config"], field="now", value=repr(now),
            expectation="a finite number"))
    number = float(now)
    if not math.isfinite(number):
        raise TicketClockError(format_message(
            MESSAGE_KEYS["config"], field="now", value=repr(now),
            expectation="a finite number"))
    return number


def _check_ttl(value: Any) -> float:
    """期限校验：有限数值且 ``> 0``；没有「永不过期」这个选项。"""
    expectation = "a finite number > 0 (a ticket always expires)"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _config_error("ttl_s", value, expectation)
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise _config_error("ttl_s", value, expectation)
    return number


def _check_tool(tool_name: Any) -> str:
    """工具名必须是非空字符串；不 strip（工具名按字面匹配）。"""
    if not isinstance(tool_name, str) or not tool_name.strip():
        raise TicketConfigError(format_message(
            MESSAGE_KEYS["tool_name"], type=type(tool_name).__name__))
    return tool_name


def _check_ticket_id(ticket_id: Any) -> str:
    """票据 ID 必须是非空字符串（不把小整数 ID 当合法票据号）。"""
    if not isinstance(ticket_id, str) or not ticket_id.strip():
        raise TicketConfigError(format_message(
            MESSAGE_KEYS["ticket_id"], type=type(ticket_id).__name__))
    return ticket_id


# ── 参数规范化（作用域指纹的基串） ────────────────────────────────

def _encode_scalar(value: Any, path: str) -> Optional[str]:
    """标量编码；不是标量时返回 None（交给容器/报错分支）。"""
    if value is None:
        return "nil"
    if value is True:
        return "bool:1"
    if value is False:
        return "bool:0"
    if isinstance(value, int):
        return "int:" + repr(int(value))
    if isinstance(value, float):
        number = float(value)
        if not math.isfinite(number):
            raise TicketConfigError(format_message(
                MESSAGE_KEYS["non_finite"], path=path, value=number))
        return "float:" + repr(number)
    if isinstance(value, str):
        return "str:%d:%s" % (len(value), value)
    return None


def _encode_map(value: Mapping, path: str, seen: set) -> str:
    """映射编码：键排序 + 键值都带类型标签。"""
    oid = id(value)
    if oid in seen:
        raise TicketConfigError(format_message(
            MESSAGE_KEYS["cycle"], path=path))
    for name in value.keys():
        if not isinstance(name, str):
            raise TicketConfigError(format_message(
                MESSAGE_KEYS["args_value"], path=path,
                type=type(name).__name__))
    seen.add(oid)
    try:
        parts: List[str] = []
        for name in sorted(value.keys()):
            child = "%s.%s" % (path, name)
            parts.append("%s=%s" % (
                _encode(name, child, seen),
                _encode(value[name], child, seen)))
    finally:
        seen.discard(oid)
    return "map{" + ",".join(parts) + "}"


def _encode_seq(value: Union[list, tuple], path: str, seen: set) -> str:
    """序列编码；元组按 JSON 语义与列表同形。"""
    oid = id(value)
    if oid in seen:
        raise TicketConfigError(format_message(
            MESSAGE_KEYS["cycle"], path=path))
    seen.add(oid)
    try:
        items = [_encode(item, "%s[%d]" % (path, index), seen)
                 for index, item in enumerate(value)]
    finally:
        seen.discard(oid)
    return "list[" + ",".join(items) + "]"


def _encode(value: Any, path: str, seen: set) -> str:
    """把 JSON 风格值编码成无歧义的规范化文本。"""
    scalar = _encode_scalar(value, path)
    if scalar is not None:
        return scalar
    if isinstance(value, Mapping):
        return _encode_map(value, path, seen)
    if isinstance(value, (list, tuple)):
        return _encode_seq(value, path, seen)
    raise TicketConfigError(format_message(
        MESSAGE_KEYS["args_value"], path=path, type=type(value).__name__))


def normalize_args(args: Any = None) -> str:
    """把工具参数归一成作用域指纹的基串；``None`` 视作空映射。"""
    if args is None:
        args = {}
    if not isinstance(args, Mapping):
        raise TicketConfigError(format_message(
            MESSAGE_KEYS["args_type"], type=type(args).__name__))
    return _encode_map(args, "$", set())


def args_fingerprint(args: Any = None) -> str:
    """参数指纹 = ``sha256(规范化参数)`` 的小写十六进制（64 字符）。"""
    canonical = normalize_args(args)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ── 票据 ──────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Ticket:
    """一枚已签发的票据（不可变；状态迁移用 ``dataclasses.replace`` 换新对象）。

    字段 ``consumed_at`` / ``revoked_at`` 是**事实时间戳**，不是布尔：
    ``None`` 表示该事件没发生过，非 ``None`` 表示发生时刻（由调用方的
    ``now`` 提供）。
    """

    ticket_id: str
    tool_name: str
    fingerprint: str
    issued_at: float
    expires_at: float
    consumed_at: Optional[float] = None
    revoked_at: Optional[float] = None

    def state_at(self, now: Any = _NOW_MISSING) -> TicketState:
        """按固定顺序判定状态：``CONSUMED`` → ``REVOKED`` → ``EXPIRED`` → ``VALID``。

        顺序是规格（见模块 docstring）：「已经用掉」压过「后来过期」，
        「已被撤销」压过「后来过期」。三重叠加（先兑现、再撤销、后过期）
        最终仍报 ``CONSUMED``，因为它在顺序最前。
        """
        stamp = _check_now(now)
        if self.consumed_at is not None:
            return TICKET_CONSUMED
        if self.revoked_at is not None:
            return TICKET_REVOKED
        if stamp >= self.expires_at:
            return TICKET_EXPIRED
        return TICKET_VALID


# ── 票据库 ────────────────────────────────────────────────────────

class ApprovalTicketStore:
    """线程安全的内存票据库（五态 + 一次性 + 期限 + 不可逆撤销）。

    参数
    ----
    ttl_s : float
        默认期限（秒），必须为有限正数；``issue(..., ttl_s=...)`` 可单张覆盖。
        不提供「永不过期」：**一张永不过期的同意票据，正是本模块要消灭的形态**。

    条目**永不删除**，因此票据 ID 不会被回收复用；代价与前提见模块 docstring
    「撤销不可逆与『不回收』的前提」（实例生命周期必须限定在一次审批会话内）。
    """

    def __init__(self, ttl_s: Any = DEFAULT_TTL_S) -> None:
        self._ttl_s = _check_ttl(ttl_s)
        self._lock = threading.Lock()
        self._tickets: Dict[str, Ticket] = {}
        self._seq = 0

    @property
    def ttl_s(self) -> float:
        """默认期限（秒）。"""
        return self._ttl_s

    def __len__(self) -> int:
        """当前库里的票据总数（含已兑现 / 已撤销 / 已过期，均为存量）。"""
        with self._lock:
            return len(self._tickets)

    # ── 签发 ──
    def issue(self, tool_name: Any, args: Any = None,
              now: Any = _NOW_MISSING, ttl_s: Any = None) -> Ticket:
        """签发一张绑定作用域的新票据（每次调用都是新 ID）。"""
        stamp = _check_now(now)
        name = _check_tool(tool_name)
        digest = args_fingerprint(args)
        ttl = self._ttl_s if ttl_s is None else _check_ttl(ttl_s)
        with self._lock:
            ticket_id = self._mint_locked()
            ticket = Ticket(ticket_id, name, digest, stamp, stamp + ttl)
            self._tickets[ticket_id] = ticket
            return ticket

    def _mint_locked(self) -> str:
        """在锁内生成不重复的 ID；``secrets`` 保证不可猜（不可猜=不可冒领）。"""
        while True:
            self._seq += 1
            candidate = "tk-%d-%s" % (self._seq, secrets.token_hex(16))
            if candidate not in self._tickets:
                return candidate

    # ── 查询 ──
    def lookup(self, ticket_id: Any, now: Any = _NOW_MISSING) -> TicketState:
        """只读查询状态；从未签发过的 ID 返回 ``TICKET_UNKNOWN``（不是 ``None``）。"""
        stamp = _check_now(now)
        tid = _check_ticket_id(ticket_id)
        with self._lock:
            ticket = self._tickets.get(tid)
            if ticket is None:
                return TICKET_UNKNOWN
            return ticket.state_at(stamp)

    # ── 兑现 ──
    def consume(self, ticket_id: Any, tool_name: Any, args: Any = None,
                now: Any = _NOW_MISSING) -> TicketState:
        """兑现一次；返回**本次操作结论**（不是票据当前状态）。

        本方法返回**本次操作结论**：成功为 ``TICKET_VALID``（可以执行），重复
        兑现为 ``TICKET_CONSUMED``（不可执行）。要查票据当前状态请用
        :meth:`lookup`。两处共用同一个枚举但语义不同：``lookup`` 是状态视图，
        这里是操作视图——写成 ``if consume(...) == CONSUMED: raise
        AlreadyUsed()`` 是**错的**，那句永远不成立。

        ``TICKET_VALID`` = 作用域匹配且票据有效，**本次已作废**，可以执行工具。
        其余四态 = 不能执行，原票据状态不变。成功之后同 ID 的 ``lookup`` /
        ``consume`` 一律得到 ``TICKET_CONSUMED``（不会改口成 ``EXPIRED``）。

        非 ``VALID`` 状态**不再比对作用域**：一张已经不能兑现的票据，作用域
        错误没有额外信息价值，也不会因此泄露参数指纹。反向约束同样成立且被
        测试锁死：**``VALID`` 状态下必须比对，不符必抛**
        :class:`TicketScopeError`，且票据保持 ``VALID``。
        """
        stamp = _check_now(now)
        tid = _check_ticket_id(ticket_id)
        name = _check_tool(tool_name)
        digest = args_fingerprint(args)
        with self._lock:
            ticket = self._tickets.get(tid)
            if ticket is None:
                return TICKET_UNKNOWN
            state = ticket.state_at(stamp)
            if state is not TICKET_VALID:
                return state
            if ticket.tool_name != name or ticket.fingerprint != digest:
                raise TicketScopeError(format_message(
                    MESSAGE_KEYS["scope"], ticket_id=tid, tool_name=name))
            self._tickets[tid] = replace(ticket, consumed_at=stamp)
            return TICKET_VALID

    # ── 撤销 ──
    def revoke(self, ticket_id: Any, now: Any = _NOW_MISSING) -> TicketState:
        """撤销一张票据；返回**本次操作结论**（必须与之后 ``lookup`` 一致）。

        成功撤销（含撤销一张已过期的票）返回 ``TICKET_REVOKED``；对已兑现票
        返回 ``TICKET_CONSUMED``，且是 **no-op：不记账、不产生任何审计事件**
        （``CONSUMED`` 优先级最高，记了也改变不了判定，只会让审计出现两个
        终态）；未知 ID 返回 ``TICKET_UNKNOWN``。

        「撤销已过期票返回什么」是两套语义的分水岭。本模块选**语义 A——撤销
        即确认作废**：内部记 ``revoked_at``，返回值也必须是 ``REVOKED``。绝不
        允许「返回 ``EXPIRED`` 但 ``lookup`` 报 ``REVOKED``」：返回值与状态不
        一致比两边都错更糟，调用方会据此判断「撤销没生效」然后继续做不该做
        的事。
        """
        stamp = _check_now(now)
        tid = _check_ticket_id(ticket_id)
        with self._lock:
            ticket = self._tickets.get(tid)
            if ticket is None:
                return TICKET_UNKNOWN
            if ticket.state_at(stamp) is TICKET_CONSUMED:
                return TICKET_CONSUMED
            if ticket.revoked_at is None:
                self._tickets[tid] = replace(ticket, revoked_at=stamp)
            return TICKET_REVOKED


# ── 文案渲染入口（形参固定叫 msg_key）────────────────────────────
def format_message(msg_key: str, lang: str = "zh", **params: Any) -> str:
    """按 :data:`I18N_ENTRIES` 渲染一条用户可见文案。

    第一个形参故意叫 ``msg_key`` 而不是 ``key``：调用方经常把占位符直接
    展开成关键字参数，若其中一个占位符叫 ``key``，形参同名就会触发
    ``TypeError: got multiple values for argument 'key'``。本项目已两次踩到
    这个坑，故此处固定命名 ``msg_key``。

    找不到词条时返回 ``msg_key`` 本身（机器码，不是自然语言）；找不到对应
    语种时回退到 ``zh``；占位符对不上时抛 ``KeyError``（调用方编码错误，
    不静默留下 ``{xxx}``）。
    """
    if not isinstance(msg_key, str):
        return ""
    entry = I18N_ENTRIES.get(msg_key)
    if entry is None:
        return msg_key
    template = entry.get(lang) or entry.get("zh") or msg_key
    return template.format(**params)


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*.py）────────
#: 本批不改语种文件；``message_key`` 与下表 key 一一对应，10 语种齐全。
#: 占位符名称跨语种一致（测试按占位符集合逐语种校验）。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.approval_ticket.error.now": {
        "zh": "now 为必填参数：本模块不读时钟，超时判定只认调用方传入的时间戳（收到 {value}）",
        "en": "now is required: this module never reads the clock; expiry is decided only by the caller timestamp (got {value})",
        "ja": "now は必須です。本モジュールは時計を読まず、期限判定は呼び出し元が渡すタイムスタンプだけで行います（受信値 {value}）",
        "ko": "now는 필수입니다. 이 모듈은 시계를 읽지 않으며 만료 판정은 호출자가 넘긴 타임스탬프로만 수행합니다(받은 값 {value})",
        "es": "now es obligatorio: este módulo nunca lee el reloj; la caducidad se decide solo con la marca de tiempo del llamador (recibido {value})",
        "fr": "now est obligatoire : ce module ne lit jamais l'horloge ; l'expiration dépend uniquement de l'horodatage fourni par l'appelant (reçu {value})",
        "de": "now ist erforderlich: Dieses Modul liest nie die Uhr; der Ablauf wird allein anhand des übergebenen Zeitstempels entschieden (erhalten: {value})",
        "ru": "now обязателен: модуль не читает часы; срок действия определяется только переданной меткой времени (получено {value})",
        "pt": "now é obrigatório: este módulo nunca lê o relógio; a expiração depende apenas do carimbo de tempo do chamador (recebido {value})",
        "zh-TW": "now 為必填參數：本模組不讀時鐘，逾時判定只認呼叫方傳入的時間戳（收到 {value}）",
    },
    "core.approval_ticket.error.config": {
        "zh": "参数 {field} 非法：{value}（期望 {expectation}）",
        "en": "invalid {field}: {value} (expected {expectation})",
        "ja": "パラメータ {field} が不正です：{value}（期待値 {expectation}）",
        "ko": "매개변수 {field}가 잘못되었습니다: {value} (기대값 {expectation})",
        "es": "Parámetro {field} no válido: {value} (se esperaba {expectation})",
        "fr": "Paramètre {field} invalide : {value} (attendu {expectation})",
        "de": "Parameter {field} ungültig: {value} (erwartet {expectation})",
        "ru": "Недопустимый параметр {field}: {value} (ожидалось {expectation})",
        "pt": "Parâmetro {field} inválido: {value} (esperado {expectation})",
        "zh-TW": "參數 {field} 非法：{value}（期望 {expectation}）",
    },
    "core.approval_ticket.error.tool_name": {
        "zh": "工具名必须是非空字符串，收到 {type}",
        "en": "tool name must be a non-empty string, got {type}",
        "ja": "ツール名は空でない文字列である必要があります（受信 {type}）",
        "ko": "도구 이름은 비어 있지 않은 문자열이어야 합니다(받은 {type})",
        "es": "El nombre de la herramienta debe ser una cadena no vacía (recibido {type})",
        "fr": "Le nom de l'outil doit être une chaîne non vide (reçu {type})",
        "de": "Der Werkzeugname muss eine nicht leere Zeichenkette sein (erhalten: {type})",
        "ru": "Имя инструмента должно быть непустой строкой (получено {type})",
        "pt": "O nome da ferramenta deve ser uma string não vazia (recebido {type})",
        "zh-TW": "工具名必須是非空字串，收到 {type}",
    },
    "core.approval_ticket.error.ticket_id": {
        "zh": "票据 ID 必须是非空字符串，收到 {type}",
        "en": "ticket id must be a non-empty string, got {type}",
        "ja": "チケット ID は空でない文字列である必要があります（受信 {type}）",
        "ko": "티켓 ID는 비어 있지 않은 문자열이어야 합니다(받은 {type})",
        "es": "El id de la entrada debe ser una cadena no vacía (recibido {type})",
        "fr": "L'identifiant du ticket doit être une chaîne non vide (reçu {type})",
        "de": "Die Ticket-ID muss eine nicht leere Zeichenkette sein (erhalten: {type})",
        "ru": "Идентификатор билета должен быть непустой строкой (получено {type})",
        "pt": "O id do ticket deve ser uma string não vazia (recebido {type})",
        "zh-TW": "票據 ID 必須是非空字串，收到 {type}",
    },
    "core.approval_ticket.error.args_type": {
        "zh": "工具参数必须是映射（dict），收到 {type}",
        "en": "tool arguments must be a mapping, got {type}",
        "ja": "ツール引数はマッピング（dict）である必要があります（受信 {type}）",
        "ko": "도구 인수는 매핑(dict)이어야 합니다(받은 {type})",
        "es": "Los argumentos de la herramienta deben ser un mapping (recibido {type})",
        "fr": "Les arguments de l'outil doivent être un mapping (reçu {type})",
        "de": "Werkzeugargumente müssen ein Mapping sein (erhalten: {type})",
        "ru": "Аргументы инструмента должны быть отображением (получено {type})",
        "pt": "Os argumentos da ferramenta devem ser um mapping (recebido {type})",
        "zh-TW": "工具參數必須是映射（dict），收到 {type}",
    },
    "core.approval_ticket.error.args_value": {
        "zh": "参数 {path} 的类型 {type} 不受支持；只接受 JSON 风格的值（且映射键必须是字符串）",
        "en": "argument {path} has unsupported type {type}; only JSON-like values are accepted (mapping keys must be strings)",
        "ja": "引数 {path} の型 {type} は未対応です。JSON 風の値のみ受け付けます（マッピングのキーは文字列に限ります）",
        "ko": "인수 {path}의 형식 {type}은 지원되지 않습니다. JSON 형식 값만 허용하며 매핑 키는 문자열이어야 합니다",
        "es": "El argumento {path} tiene el tipo {type} no admitido; solo se aceptan valores tipo JSON (las claves del mapping deben ser cadenas)",
        "fr": "L'argument {path} a le type {type} non pris en charge ; seules les valeurs de type JSON sont acceptées (les clés du mapping doivent être des chaînes)",
        "de": "Argument {path} hat den nicht unterstützten Typ {type}; nur JSON-artige Werte werden akzeptiert (Mapping-Schlüssel müssen Zeichenketten sein)",
        "ru": "Аргумент {path} имеет неподдерживаемый тип {type}; принимаются только значения в стиле JSON (ключи отображения должны быть строками)",
        "pt": "O argumento {path} tem o tipo {type} não suportado; apenas valores no estilo JSON são aceitos (chaves de mapping devem ser strings)",
        "zh-TW": "參數 {path} 的型別 {type} 不受支援；只接受 JSON 風格的值（且映射鍵必須是字串）",
    },
    "core.approval_ticket.error.cycle": {
        "zh": "参数 {path} 存在环引用，无法生成稳定指纹",
        "en": "argument {path} contains a reference cycle and cannot produce a stable fingerprint",
        "ja": "引数 {path} に循環参照があるため、安定した指紋を生成できません",
        "ko": "인수 {path}에 순환 참조가 있어 안정적인 지문을 만들 수 없습니다",
        "es": "El argumento {path} contiene una referencia circular y no puede producir una huella estable",
        "fr": "L'argument {path} contient une référence circulaire et ne peut pas produire une empreinte stable",
        "de": "Argument {path} enthält einen Zyklus und kann keinen stabilen Fingerabdruck erzeugen",
        "ru": "Аргумент {path} содержит циклическую ссылку и не может дать стабильный отпечаток",
        "pt": "O argumento {path} contém uma referência circular e não pode gerar uma impressão estável",
        "zh-TW": "參數 {path} 存在環引用，無法產生穩定指紋",
    },
    "core.approval_ticket.error.non_finite": {
        "zh": "参数 {path} 是非有限浮点（{value}），无法生成稳定指纹",
        "en": "argument {path} is a non-finite float ({value}) and cannot produce a stable fingerprint",
        "ja": "引数 {path} は非有限の浮動小数点（{value}）のため、安定した指紋を生成できません",
        "ko": "인수 {path}는 유한하지 않은 부동소수점({value})이라 안정적인 지문을 만들 수 없습니다",
        "es": "El argumento {path} es un flotante no finito ({value}) y no puede producir una huella estable",
        "fr": "L'argument {path} est un flottant non fini ({value}) et ne peut pas produire une empreinte stable",
        "de": "Argument {path} ist ein nicht endlicher Gleitkommawert ({value}) und kann keinen stabilen Fingerabdruck erzeugen",
        "ru": "Аргумент {path} — неконечное число с плавающей точкой ({value}); стабильный отпечаток невозможен",
        "pt": "O argumento {path} é um float não finito ({value}) e não pode gerar uma impressão estável",
        "zh-TW": "參數 {path} 是非有限浮點（{value}），無法產生穩定指紋",
    },
    "core.approval_ticket.error.scope": {
        "zh": "票据 {ticket_id} 的作用域与本次调用不匹配（工具 {tool_name} + 参数指纹），拒绝兑现",
        "en": "ticket {ticket_id} does not match this call's scope (tool {tool_name} + argument fingerprint); refusing to redeem",
        "ja": "チケット {ticket_id} のスコープが今回の呼び出しと一致しません（ツール {tool_name} + 引数指紋）。引き換えを拒否します",
        "ko": "티켓 {ticket_id}의 범위가 이번 호출과 일치하지 않습니다(도구 {tool_name} + 인수 지문). 사용을 거부합니다",
        "es": "La entrada {ticket_id} no coincide con el alcance de esta llamada (herramienta {tool_name} + huella de argumentos); se rechaza el canje",
        "fr": "Le ticket {ticket_id} ne correspond pas à la portée de cet appel (outil {tool_name} + empreinte des arguments) ; rachat refusé",
        "de": "Ticket {ticket_id} passt nicht zum Bereich dieses Aufrufs (Werkzeug {tool_name} + Argument-Fingerabdruck); Einlösung abgelehnt",
        "ru": "Билет {ticket_id} не соответствует области этого вызова (инструмент {tool_name} + отпечаток аргументов); погашение отклонено",
        "pt": "O ticket {ticket_id} não corresponde ao escopo desta chamada (ferramenta {tool_name} + impressão dos argumentos); resgate recusado",
        "zh-TW": "票據 {ticket_id} 的作用域與本次呼叫不匹配（工具 {tool_name} + 參數指紋），拒絕兌現",
    },
}
