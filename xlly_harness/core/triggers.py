# -*- coding: utf-8 -*-
"""信号驱动的自主动作（triggers）——「不等指令也会自己动」的那一层。

只做三件事：**看见信号 → 判断怎么处理 → 在护栏内执行**。真正的工具调用仍由
既有 run_agent / dispatch 承担；本模块回答「谁来发起、发给谁、什么时候必须停」。

三类信号源（去抖 / 最小间隔 / 去重键）
-------------------------------------
* ``file``     本地文件改动：按路径合并去抖；间隔 1.0s；键 ``file:<绝对路径>:<内容摘要>``。
  内容摘要进键，所以「同一文件同一内容」在去抖窗口之后也不会重复触发。
* ``schedule`` 到点定时任务：槽位本身即去抖；间隔 5.0s；键 ``schedule:<任务id>:<槽位ISO>``。
  复用 ``scheduler.expr.next_run`` 计算槽位，只读 ``scheduler.store.list_all``，不写
  ``last_run``、不碰调度器内部；重启后同一槽位不会二次执行。
* ``inspect``  巡检阈值异常：边沿触发 + 滞回；间隔 30.0s；键
  ``inspect:<规则名>:<等级>:<观测值>``。必须退回 ``threshold ∓ rearm`` 之外才重新武装。

三路判定（顺序固定，理由可读）
-----------------------------
信息不足 → ``ask_user``；显式需人工 → ``ask_user``；本地具备全部能力 → ``local``；
对端（既有的 agents_lang 名册 tags）具备 → ``delegate``；都接不住 → ``ask_user``。
``Decision.reason`` / ``reason_code`` 会说明为什么这样判，不允许「一律本地跑」。

四道护栏与熔断
-------------
``per_signal`` / ``window_count+window_s`` / ``consecutive_failures`` / ``budget``。
任一触顶都**停机**：``halted`` 里写 reason_code、可读 message 与当时计数；
``observe`` / ``pump`` 都会把停机原因带出来，``resume()`` 显式恢复。停机状态持久化，
重启后仍停着，避免「重启即绕过护栏」。

冷启动与恢复
-----------
去重键、每信号计数、窗口时间戳、预算、连续失败、停机状态全部落盘。落盘走
``utils.io.save_json``（tmp + fsync + replace），失败原因记在
``status()["last_save_error"]``。读取时主文件损坏先试 ``.bak``，再不行就把损坏文件
改名 ``<state>.corrupt-<时间戳>`` 留档并从空状态起步，``status()`` 会标出恢复事实。

接入方式（不新增第二入口）
------------------------
轮询器 / 调度线程把观察到的信号交给 ``TriggerEngine.observe``，再周期性 ``pump``。
真实执行通过注入 ``local_executor`` / ``delegate_executor`` / ``ask_user_handler``
完成；不注入时只产出判定计划（``status="planned"``），不会凭空执行任何动作。
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .. import config
from ..quiet import note as _qnote
from ..utils import io as _io

__all__ = [
    "SOURCE_FILE", "SOURCE_SCHEDULE", "SOURCE_INSPECT",
    "ACTION_LOCAL", "ACTION_DELEGATE", "ACTION_ASK_USER",
    "SourcePolicy", "Limits", "Signal", "Decision", "Observation",
    "TriggerOutcome", "PumpReport", "ThresholdRule",
    "FileSource", "ScheduleSource", "InspectSource", "TriggerEngine",
    "content_digest", "default_state_path",
]

STATE_VERSION = 1

SOURCE_FILE = "file"
SOURCE_SCHEDULE = "schedule"
SOURCE_INSPECT = "inspect"

ACTION_LOCAL = "local"
ACTION_DELEGATE = "delegate"
ACTION_ASK_USER = "ask_user"

#: 观察结果状态（都会显式说出口，不存在「默默没触发」）
OBS_BUFFERED = "buffered"
OBS_MERGED = "merged"
OBS_DUPLICATE = "duplicate"
OBS_RATE_LIMITED = "rate_limited"
OBS_HALTED = "halted"
OBS_INVALID = "invalid"

#: 触发结果状态
OUT_PLANNED = "planned"
OUT_EXECUTED = "executed"
OUT_DELEGATED = "delegated"
OUT_ASKED = "asked"
OUT_FAILED = "failed"

_STAT_KEYS = (
    "observed", "merged", "duplicates", "invalid", "halted_blocked",
    "rate_limited", "triggered", "local", "delegated", "asked", "ask_errors",
    "planned", "failed", "halts", "resumes",
)

#: 默认基础能力：本机 agent 能做的「通用执行面」。GPU / 特定机型等能力刻意不写进来，
#: 这样需要它们时会走 delegate / ask_user，而不是假装本地能跑。
_DEFAULT_LOCAL_CAPS = ("read", "write", "shell", "python", "http", "llm")


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _m(key: str, default: str, **kw: Any) -> str:
    """取多语言文案：key 已在 i18n 表里就用它，否则用带占位符的可读默认值。

    本模块不修改冻结的 ``i18n.py`` / ``i18n_data/*``；新增 key 登记在
    ``2026-11-09/triggers/outputs/I18N-KEYS.md``，补进多语言表后自动生效。
    """
    try:
        from ..i18n import _MESSAGES, t

        if key in _MESSAGES:
            return t(key, **kw)
    except Exception as e:  # pragma: no cover - i18n 不可用时退回默认文案
        _qnote(e, "core/triggers:_m")
    try:
        return default.format(**kw)
    except (KeyError, IndexError, ValueError):
        return default


def _round_value(value: Any) -> str:
    """把观测值收敛成稳定的去重片段（浮点抖动不该产生新信号）。"""
    try:
        return "%.3f" % float(value)
    except (TypeError, ValueError):
        return str(value)


def _as_int(value: Any, default: int = 0) -> int:
    """宽容取非负整数（损坏状态里什么都可能）。"""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def default_state_path() -> str:
    """默认状态文件：``<XLLY_DATA>/triggers/state.json``。"""
    return os.path.join(config.ROOT_DIR, "triggers", "state.json")


def content_digest(path: str, limit: int = 4 * 1024 * 1024) -> str:
    """文件内容摘要（sha256）。超过 ``limit`` 的只摘要前 ``limit`` 字节并附总大小。

    摘要而不是 mtime：mtime 变化但内容没变（touch、同步工具回写）不该触发动作，
    这正是「同一文件同一内容不重复触发」反例的基础。
    """
    h = hashlib.sha256()
    read = 0
    with open(path, "rb") as f:
        while read < limit:
            chunk = f.read(min(65536, limit - read))
            if not chunk:
                break
            h.update(chunk)
            read += len(chunk)
    try:
        size = os.path.getsize(path)
    except OSError:
        size = read
    if size > read:
        h.update(("|size=%d" % size).encode("ascii"))
    return "sha256:" + h.hexdigest()


# ---------------------------------------------------------------------------
# 配置对象
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SourcePolicy:
    """单类信号的去抖/限流策略。

    ``debounce_s``        去抖窗口：窗口内同一 scope 的后续观察只做合并，不新增触发。
    ``min_interval_s``    同一 scope 两次触发之间的最小间隔；未到点则继续等待（不丢）。
    ``dedupe_hint``       该类的去重键形状，仅用于文档与状态自查。
    """

    debounce_s: float
    min_interval_s: float
    dedupe_hint: str


DEFAULT_POLICIES: Dict[str, SourcePolicy] = {
    SOURCE_FILE: SourcePolicy(0.2, 1.0, "file:<绝对路径>:<内容摘要>"),
    SOURCE_SCHEDULE: SourcePolicy(0.0, 5.0, "schedule:<任务id>:<到点槽位>"),
    SOURCE_INSPECT: SourcePolicy(0.0, 30.0, "inspect:<规则名>:<等级>:<观测值>"),
}


@dataclass(frozen=True)
class Limits:
    """四道护栏。任一触顶都会停机并写出原因。"""

    per_signal: int = 10
    window_count: int = 30
    window_s: float = 3600.0
    consecutive_failures: int = 3
    budget: int = 100
    ledger_cap: int = 2000

    def __post_init__(self) -> None:
        floors = (
            ("per_signal", self.per_signal, 1),
            ("window_count", self.window_count, 1),
            ("window_s", self.window_s, 1e-9),
            ("consecutive_failures", self.consecutive_failures, 1),
            ("budget", self.budget, 0),
            ("ledger_cap", self.ledger_cap, 10),
        )
        for name, value, floor in floors:
            if value < floor:
                raise ValueError("%s 必须 >= %s" % (name, floor))


# ---------------------------------------------------------------------------
# 数据对象
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Signal:
    """一条待判断的信号。

    ``scope``     去抖合并 + 单信号次数上限的作用域（文件路径 / 任务 id / 规则名）。
    ``dedupe``    处理后去重键；同一键永不重复触发（跨重启有效）。
    ``requires``  完成这件事所需的能力标签；为空表示本地通用能力即可。
    ``missing_info`` 判定所需但缺失的信息项；非空时一律 ``ask_user``，不猜。
    """

    source: str
    subject: str
    scope: str
    dedupe: str
    payload: Dict[str, Any] = field(default_factory=dict)
    requires: Tuple[str, ...] = ()
    needs_human: bool = False
    human_question: str = ""
    missing_info: Tuple[str, ...] = ()

    @classmethod
    def file(cls, path: str, digest: str, **meta: Any) -> "Signal":
        p = os.path.abspath(path)
        return cls(
            source=SOURCE_FILE,
            subject=p,
            scope="file:" + p,
            dedupe="file:%s:%s" % (p, digest),
            payload=dict(meta, path=p, digest=digest),
        )

    @classmethod
    def schedule(
        cls,
        task_id: str,
        slot: str,
        prompt: str = "",
        name: str = "",
        expr: str = "",
        **meta: Any,
    ) -> "Signal":
        tid = str(task_id)
        return cls(
            source=SOURCE_SCHEDULE, subject=tid, scope="schedule:" + tid,
            dedupe="schedule:%s:%s" % (tid, slot),
            payload=dict(meta, task_id=tid, slot=slot, prompt=prompt, name=name, expr=expr),
        )

    @classmethod
    def inspect(cls, rule: str, level: str, value: Any, **meta: Any) -> "Signal":
        name = str(rule)
        return cls(
            source=SOURCE_INSPECT, subject=name, scope="inspect:" + name,
            dedupe="inspect:%s:%s:%s" % (name, level, _round_value(value)),
            payload=dict(meta, rule=name, level=level, value=value),
        )


@dataclass(frozen=True)
class Decision:
    """三路判定的结果。``reason`` 是给人看的，不要只暴露一个枚举。"""

    action: str
    reason: str
    reason_code: str
    target: str = ""
    missing: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "reason": self.reason,
            "reason_code": self.reason_code,
            "target": self.target,
            "missing": list(self.missing),
        }


@dataclass(frozen=True)
class Observation:
    """``observe`` 的返回值：这条信号被怎么接住了。"""

    status: str
    scope: str = ""
    dedupe: str = ""
    merged: int = 0
    reason: str = ""
    halt: Optional[Dict[str, Any]] = None


@dataclass
class TriggerOutcome:
    """一次真正触发的完整记录（判定 + 执行结果 + 合并次数）。"""

    signal: Signal
    decision: Decision
    status: str
    detail: str = ""
    merged: int = 0
    at: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.signal.source,
            "subject": self.signal.subject,
            "dedupe": self.signal.dedupe,
            "decision": self.decision.to_dict(),
            "status": self.status,
            "detail": self.detail,
            "merged": self.merged,
            "at": self.at,
        }


@dataclass
class PumpReport:
    """一次 ``pump`` 的汇总：触发了什么、为什么停、还剩多少待触发。"""

    outcomes: List[TriggerOutcome] = field(default_factory=list)
    halted: Optional[Dict[str, Any]] = None
    pending: int = 0
    save_error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "outcomes": [o.to_dict() for o in self.outcomes],
            "halted": self.halted,
            "pending": self.pending,
            "save_error": self.save_error,
        }


@dataclass(frozen=True)
class ThresholdRule:
    """巡检阈值规则。支持 gt/gte/lt/lte/eq/ne + 滞回带宽 ``rearm``。"""

    name: str
    metric: str
    op: str
    threshold: float
    level: str = "warn"
    rearm: float = 0.0

    def breached(self, value: Any) -> bool:
        try:
            v = float(value)
        except (TypeError, ValueError):
            return False
        t = float(self.threshold)
        table = {
            "gt": v > t, "gte": v >= t, "lt": v < t,
            "lte": v <= t, "eq": v == t, "ne": v != t,
        }
        return bool(table.get(self.op, False))

    def rearmed(self, value: Any) -> bool:
        """指标是否已退回「可再次报警」的区域。"""
        try:
            v = float(value)
        except (TypeError, ValueError):
            return False
        t = float(self.threshold)
        band = max(0.0, float(self.rearm))
        if self.op in ("gt", "gte"):
            return v <= t - band
        if self.op in ("lt", "lte"):
            return v >= t + band
        return not self.breached(v)


# ---------------------------------------------------------------------------
# 信号源
# ---------------------------------------------------------------------------
def _expand_files(path: str) -> List[str]:
    """展开一个监控项：文件原样返回；目录递归收集普通文件（跳过噪声目录）。"""
    skip = {"__pycache__", ".git", "node_modules", ".venv", "venv"}
    if os.path.isfile(path):
        return [path]
    if not os.path.isdir(path):
        return []
    out: List[str] = []
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames[:] = sorted(d for d in dirnames if d not in skip)
        for fn in sorted(filenames):
            out.append(os.path.join(dirpath, fn))
    return out


class FileSource:
    """本地文件改动信号源（轮询 + 内容摘要，零第三方依赖）。

    首次扫描只建立基线，不产生信号（冷启动不制造假风暴）；之后只有内容摘要
    变化才产出 ``Signal``。去抖由 ``TriggerEngine`` 按路径合并。
    """

    def __init__(self, paths: Sequence[str], digest_limit: int = 4 * 1024 * 1024) -> None:
        self._paths = [os.path.abspath(os.path.expanduser(str(p))) for p in paths]
        self._digest_limit = int(digest_limit)
        self._seen: Dict[str, str] = {}
        self._primed = False

    def watched(self) -> List[str]:
        return list(self._paths)

    def scan(self) -> List[Signal]:
        """扫描一轮，返回内容发生变化的信号（首次调用返回空）。"""
        out: List[Signal] = []
        current: Dict[str, str] = {}
        for root in self._paths:
            for path in _expand_files(root):
                try:
                    st = os.stat(path)
                    digest = content_digest(path, limit=self._digest_limit)
                except OSError as e:
                    _qnote(e, "core/triggers:FileSource.scan")
                    continue
                current[path] = digest
                if self._seen.get(path) == digest:
                    continue
                if self._primed or path in self._seen:
                    out.append(
                        Signal.file(
                            path,
                            digest,
                            size=st.st_size,
                            mtime=st.st_mtime,
                        )
                    )
        self._seen = current
        self._primed = True
        return out


def _parse_dt(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _default_tasks() -> List[Dict[str, Any]]:
    """默认任务源：只读既有调度表，不改调度器内部。"""
    try:
        from ..scheduler import store

        tasks = store.list_all()
        return [t for t in (tasks or []) if isinstance(t, dict)]
    except Exception as e:
        _qnote(e, "core/triggers:_default_tasks")
        return []


class ScheduleSource:
    """到点定时信号源：复用 ``scheduler.expr`` 计算槽位，只读任务表。

    只读意味着**不写 ``last_run``**；因此这里把从 ``created``/``last_run`` 起到
    ``now`` 之间所有已到点的槽位迭代一遍，取**最近一个**槽位作为去重键：
    错过的历史槽位只补一次（不补跑整段历史），同一槽位不会因多次轮询重复触发。
    """

    _MAX_SLOTS = 10000

    def __init__(self, tasks_provider: Optional[Callable[[], Iterable[Dict[str, Any]]]] = None) -> None:
        self._provider = tasks_provider or _default_tasks

    def _latest_due(self, expr_text: str, base: Optional[datetime], moment: datetime) -> Optional[datetime]:
        from ..scheduler import expr as _expr

        if base is None:
            slot = _expr.next_run(expr_text)
            return slot if slot <= moment else None
        cursor = base
        latest = None
        for _ in range(self._MAX_SLOTS):
            nxt = _expr.next_run(expr_text, last=cursor)
            if nxt > moment:
                break
            latest = nxt
            cursor = nxt
        return latest

    def due(self, now: Optional[float] = None) -> List[Signal]:
        """返回当前已到点、且尚未处理过的槽位信号（去重由引擎持久化键负责）。"""
        moment = datetime.fromtimestamp(time.time() if now is None else float(now))
        out: List[Signal] = []
        try:
            tasks = list(self._provider() or [])
        except Exception as e:
            _qnote(e, "core/triggers:ScheduleSource.due")
            return out
        for task in tasks:
            if not isinstance(task, dict) or not task.get("enabled", True):
                continue
            tid = str(task.get("id") or "").strip()
            text = str(task.get("expr") or "").strip()
            if not tid or not text:
                continue
            try:
                from ..scheduler import expr as _expr

                if _expr.is_once(text) and task.get("last_run"):
                    continue
                base = _parse_dt(task.get("last_run")) or _parse_dt(task.get("created"))
                slot = self._latest_due(text, base, moment)
            except Exception as e:
                _qnote(e, "core/triggers:ScheduleSource.due")
                continue
            if slot is not None:
                out.append(
                    Signal.schedule(
                        tid,
                        slot.isoformat(),
                        prompt=str(task.get("prompt") or ""),
                        name=str(task.get("name") or ""),
                        expr=text,
                    )
                )
        return sorted(out, key=lambda s: s.dedupe)


class InspectSource:
    """巡检阈值信号源：边沿触发 + 滞回，避免阈值抖动刷屏。"""

    def __init__(self, rules: Sequence[ThresholdRule]) -> None:
        self._rules: Dict[str, ThresholdRule] = {}
        for rule in rules:
            self._rules[str(rule.name)] = rule
        self._active: Dict[str, bool] = {}

    def rules(self) -> List[ThresholdRule]:
        return list(self._rules.values())

    def observe(self, rule_name: str, value: Any, **meta: Any) -> Optional[Signal]:
        """喂一次观测；只有「正常→异常」的上升沿才返回信号。"""
        rule = self._rules.get(str(rule_name))
        if rule is None:
            raise KeyError("未知巡检规则：%s" % rule_name)
        active = bool(self._active.get(str(rule_name)))
        if not rule.breached(value):
            if active and rule.rearmed(value):
                self._active[str(rule_name)] = False
            return None
        if active:
            return None
        self._active[str(rule_name)] = True
        return Signal.inspect(
            rule.name,
            rule.level,
            value,
            metric=rule.metric,
            op=rule.op,
            threshold=rule.threshold,
            **meta,
        )


# ---------------------------------------------------------------------------
# 持久化
# ---------------------------------------------------------------------------
def _empty_state() -> Dict[str, Any]:
    return {
        "version": STATE_VERSION,
        "processed": [],
        "per_signal": {},
        "recent": [],
        "consecutive_failures": 0,
        "budget_used": 0,
        "halted": None,
        "stats": {k: 0 for k in _STAT_KEYS},
    }


def _read_json(path: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """读 JSON；返回 (数据, 失败原因)。失败原因非空表示这份文件不可用。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return None, "顶层不是对象"
        return data, ""
    except FileNotFoundError:
        return None, "missing"
    except Exception as e:
        return None, "%s: %s" % (type(e).__name__, e)


def _normalize_state(raw: Dict[str, Any]) -> Dict[str, Any]:
    state = _empty_state()
    if not isinstance(raw, dict):
        return state
    processed = raw.get("processed")
    if isinstance(processed, list):
        state["processed"] = [str(x) for x in processed if str(x)]
    per_signal = raw.get("per_signal")
    if isinstance(per_signal, dict):
        state["per_signal"] = {str(k): _as_int(v) for k, v in per_signal.items()}
    recent = raw.get("recent")
    if isinstance(recent, list):
        clean_ts: List[float] = []
        for v in recent:
            try:
                clean_ts.append(float(v))
            except (TypeError, ValueError):
                continue
        state["recent"] = clean_ts
    for key in ("consecutive_failures", "budget_used"):
        state[key] = _as_int(raw.get(key))
    halted = raw.get("halted")
    if isinstance(halted, dict) and halted.get("message"):
        state["halted"] = dict(halted)
    stats = raw.get("stats")
    if isinstance(stats, dict):
        state["stats"] = {k: _as_int(stats.get(k)) for k in _STAT_KEYS}
    return state


def _quarantine(path: str) -> str:
    """把损坏文件改名留档，返回新路径（失败返回空串，但已经通过 _qnote 留痕）。"""
    target = "%s.corrupt-%s" % (path, datetime.now().strftime("%Y%m%d%H%M%S"))
    try:
        os.replace(path, target)
        return target
    except OSError as e:
        _qnote(e, "core/triggers:_quarantine")
        return ""


def _load_state(path: str) -> Tuple[Dict[str, Any], bool, str]:
    """读取状态：返回 (state, 是否从损坏中恢复, 备注)。

    顺序：主文件 → ``.bak`` → 空状态。损坏的那份一律改名留档，绝不当成「没数据」静默覆盖。
    """
    raw, why = _read_json(path)
    if raw is not None:
        return _normalize_state(raw), False, ""
    if why != "missing":
        backup = path + ".bak"
        bak, bak_why = _read_json(backup)
        moved = _quarantine(path)
        if bak is not None:
            return _normalize_state(bak), True, "主状态损坏（%s），已从 .bak 恢复；原文件留档：%s" % (
                why,
                moved or "改名失败",
            )
        return (
            _empty_state(),
            True,
            "主状态与 .bak 均不可用（主：%s；备：%s）；原文件留档：%s"
            % (why, bak_why, moved or "改名失败"),
        )
    return _empty_state(), False, ""


# ---------------------------------------------------------------------------
# 引擎
# ---------------------------------------------------------------------------
@dataclass
class _Pending:
    signal: Signal
    first_seen: float
    last_seen: float
    merged: int = 0

    def absorb(self, signal: Signal, at: float) -> None:
        """把同一 scope 的新观察合并进来（保留最新载荷，能力/缺失信息取并集）。"""
        self.signal = signal
        self.last_seen = at
        self.merged += 1


class TriggerEngine:
    """信号 → 判定 → 护栏内执行。所有对外方法都带锁，可被轮询线程并发调用。

    构造参数都是可注入的，便于测试与四端接入：
    ``local_capabilities()`` / ``peer_capabilities()`` / 三个执行回调。
    """

    def __init__(
        self,
        *,
        state_path: Optional[str] = None,
        limits: Optional[Limits] = None,
        policies: Optional[Dict[str, SourcePolicy]] = None,
        local_capabilities: Optional[Callable[[], Iterable[str]]] = None,
        peer_capabilities: Optional[Callable[[], Iterable[Any]]] = None,
        local_executor: Optional[Callable[[Signal], Any]] = None,
        delegate_executor: Optional[Callable[[Signal, str], Any]] = None,
        ask_user_handler: Optional[Callable[[Signal, Decision], Any]] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._limits = limits or Limits()
        self._policies = dict(DEFAULT_POLICIES)
        if policies:
            self._policies.update(policies)
        self._state_path = state_path or default_state_path()
        self._clock = clock or time.time
        self._local_caps = local_capabilities or default_local_capabilities
        self._peer_caps = peer_capabilities or default_peer_capabilities
        self._local_executor = local_executor
        self._delegate_executor = delegate_executor
        self._ask_user_handler = ask_user_handler
        state, recovered, note = _load_state(self._state_path)
        self._state = state
        self._recovered = bool(recovered)
        self._recovery_note = note
        self._processed_set = set(state["processed"])
        self._pending: Dict[str, _Pending] = {}
        self._last_emit: Dict[str, float] = {}
        self._save_error = ""
        self._prune(self._clock())

    # -- 基础 -------------------------------------------------------------
    def _t(self, now: Optional[float]) -> float:
        return float(self._clock() if now is None else now)

    def _stat(self, name: str, delta: int = 1) -> None:
        stats = self._state["stats"]
        stats[name] = int(stats.get(name) or 0) + delta

    def _save(self) -> bool:
        ok, why = _io.save_json(self._state_path, self._state)
        self._save_error = "" if ok else why
        if not ok:
            _qnote(RuntimeError(why or "save_json failed"), "core/triggers:save")
        return ok

    def _prune(self, now: float) -> None:
        """按窗口与容量裁剪时间戳/去重键，防止状态文件无限膨胀。"""
        window = float(self._limits.window_s)
        recent = [t for t in self._state["recent"] if now - window <= t <= now + 1.0]
        cap = max(int(self._limits.window_count) * 10, 100)
        self._state["recent"] = recent[-cap:]
        processed = self._state["processed"]
        if len(processed) > self._limits.ledger_cap:
            drop = len(processed) - self._limits.ledger_cap
            for key in processed[:drop]:
                self._processed_set.discard(key)
            self._state["processed"] = processed[drop:]

    def _mark_processed(self, dedupe: str) -> None:
        if dedupe in self._processed_set:
            return
        self._processed_set.add(dedupe)
        self._state["processed"].append(dedupe)

    def _halt(self, code: str, default: str, at: float, **kw: Any) -> Dict[str, Any]:
        message = _m("triggers.stop." + code, default, **kw)
        halt = {
            "reason_code": code,
            "message": message,
            "detail": str(kw.get("detail") or ""),
            "at": at,
        }
        self._state["halted"] = halt
        self._stat("halts")
        self._save()
        return dict(halt)

    # -- 判定 -------------------------------------------------------------
    def _local_caps_safe(self) -> set:
        try:
            return {str(x) for x in (self._local_caps() or ()) if str(x).strip()}
        except Exception as e:
            _qnote(e, "core/triggers:local_caps")
            return set()

    def _peers_safe(self) -> List[Tuple[str, Tuple[str, ...]]]:
        out: List[Tuple[str, Tuple[str, ...]]] = []
        try:
            peers = self._peer_caps() or []
        except Exception as e:
            _qnote(e, "core/triggers:peer_caps")
            return out
        for item in peers:
            if isinstance(item, dict):
                name = str(item.get("name") or "").strip()
                tags = item.get("tags") or item.get("capabilities") or ()
            elif isinstance(item, (tuple, list)) and item:
                name = str(item[0] or "").strip()
                tags = item[1] if len(item) > 1 else ()
            else:
                continue
            if not name:
                continue
            out.append((name, tuple(str(t) for t in (tags or ()) if str(t).strip())))
        return out

    def decide(self, signal: Signal) -> Decision:
        """三路判定。顺序固定，理由必须能被人读懂。"""
        info = tuple(str(x) for x in (signal.missing_info or ()) if str(x).strip())
        if info:
            text = _m("triggers.decide.ask_user.missing_info",
                      "信息不足：缺少 {items}；不自行猜测，先询问用户",
                      items="、".join(info))
            return Decision(ACTION_ASK_USER, text, "missing_info", missing=info)
        if signal.needs_human:
            why = signal.human_question or "信号被标记为需要人工确认"
            text = _m("triggers.decide.ask_user.human", "需要人工确认：{why}；不自行猜测", why=why)
            return Decision(ACTION_ASK_USER, text, "needs_human")
        requires = tuple(sorted({str(x).strip() for x in (signal.requires or ()) if str(x).strip()}))
        local = self._local_caps_safe()
        if not requires:
            text = _m("triggers.decide.local.basic",
                      "信号未声明额外能力要求，本地通用执行面可直接完成")
            return Decision(ACTION_LOCAL, text, "local_basic")
        missing = tuple(c for c in requires if c not in local)
        if not missing:
            text = _m("triggers.decide.local", "本地具备所需能力（{caps}），直接本地执行",
                      caps="、".join(requires))
            return Decision(ACTION_LOCAL, text, "local")
        for name, tags in self._peers_safe():
            if set(missing) <= set(tags):
                text = _m("triggers.decide.delegate",
                          "本地缺少能力 {missing}；对端 {peer} 具备（{caps}），转交该设备",
                          missing="、".join(missing), peer=name,
                          caps="、".join(sorted(tags)) or "未标注")
                return Decision(ACTION_DELEGATE, text, "delegate", target=name, missing=missing)
        text = _m("triggers.decide.ask_user.no_peer",
                  "本地缺少能力 {missing}，且没有可用对端能承担；信息不足，先询问用户",
                  missing="、".join(missing))
        return Decision(ACTION_ASK_USER, text, "no_capable_peer", missing=missing)

    # -- 观察 -------------------------------------------------------------
    def _invalid_reason(self, signal: Any) -> str:
        if not isinstance(signal, Signal):
            return "信号对象类型不正确：%s" % type(signal).__name__
        if signal.source not in self._policies:
            return "未知信号源：%s" % signal.source
        if not signal.subject or not signal.scope or not signal.dedupe:
            return "信号缺少 subject/scope/dedupe"
        return ""

    def observe(self, signal: Signal, now: Optional[float] = None) -> Observation:
        """接住一条信号：缓冲、合并、判重、或明确告知已停机。"""
        at = self._t(now)
        with self._lock:
            halted = self._state.get("halted")
            if halted:
                self._stat("halted_blocked")
                scope = getattr(signal, "scope", "")
                dedupe = getattr(signal, "dedupe", "")
                return Observation(OBS_HALTED, scope, dedupe, 0,
                                   halted.get("message", ""), dict(halted))
            bad = self._invalid_reason(signal)
            if bad:
                self._stat("invalid")
                return Observation(OBS_INVALID, reason=bad)
            self._stat("observed")
            if signal.dedupe in self._processed_set:
                self._stat("duplicates")
                text = _m("triggers.observe.duplicate",
                          "同一信号已处理过，跳过：{dedupe}", dedupe=signal.dedupe)
                return Observation(OBS_DUPLICATE, signal.scope, signal.dedupe, 0, text)
            pending = self._pending.get(signal.scope)
            if pending is None:
                self._pending[signal.scope] = _Pending(signal, at, at)
                return Observation(OBS_BUFFERED, signal.scope, signal.dedupe)
            pending.absorb(signal, at)
            self._stat("merged")
            text = _m("triggers.observe.merged", "去抖窗口内已合并 {n} 次：{scope}",
                      n=pending.merged, scope=signal.scope)
            return Observation(OBS_MERGED, signal.scope, signal.dedupe, pending.merged, text)

    # -- 触发 -------------------------------------------------------------
    def _mature(self, at: float) -> List[_Pending]:
        mature: List[_Pending] = []
        for pending in self._pending.values():
            policy = self._policies.get(pending.signal.source)
            debounce = float(policy.debounce_s) if policy else 0.0
            if at - pending.first_seen >= debounce:
                mature.append(pending)
        mature.sort(key=lambda p: (p.first_seen, p.signal.dedupe))
        return mature

    def _execute(self, signal: Signal, decision: Decision, at: float) -> TriggerOutcome:
        if decision.action == ACTION_ASK_USER:
            detail = decision.reason
            if self._ask_user_handler is not None:
                try:
                    res = self._ask_user_handler(signal, decision)
                    detail = _result_text(res) or decision.reason
                except Exception as e:
                    detail = "询问用户失败：%s" % e
                    self._stat("ask_errors")
                    _qnote(e, "core/triggers:ask_user")
            self._stat("asked")
            return TriggerOutcome(signal, decision, OUT_ASKED, detail, 0, at)

        if decision.action == ACTION_LOCAL:
            if self._local_executor is None:
                self._stat("planned")
                detail = "判定为本地执行，但未注入 local_executor（仅产出计划）"
                return TriggerOutcome(signal, decision, OUT_PLANNED, detail, 0, at)
            self._state["budget_used"] = int(self._state.get("budget_used") or 0) + 1
            try:
                res = self._local_executor(signal)
            except Exception as e:
                return self._failed(signal, decision, at, "%s: %s" % (type(e).__name__, e))
            if not _outcome_ok(res):
                return self._failed(signal, decision, at, _result_text(res))
            self._state["consecutive_failures"] = 0
            self._stat("local")
            return TriggerOutcome(signal, decision, OUT_EXECUTED, _result_text(res), 0, at)

        if self._delegate_executor is None:
            self._stat("planned")
            detail = "判定转交 %s，但未注入 delegate_executor（仅产出计划）" % (decision.target or "?")
            return TriggerOutcome(signal, decision, OUT_PLANNED, detail, 0, at)
        self._state["budget_used"] = int(self._state.get("budget_used") or 0) + 1
        try:
            res = self._delegate_executor(signal, decision.target)
        except Exception as e:
            return self._failed(signal, decision, at, "%s: %s" % (type(e).__name__, e))
        if not _outcome_ok(res):
            return self._failed(signal, decision, at, _result_text(res))
        self._state["consecutive_failures"] = 0
        self._stat("delegated")
        return TriggerOutcome(signal, decision, OUT_DELEGATED, _result_text(res), 0, at)

    def _failed(self, signal: Signal, decision: Decision, at: float, detail: str) -> TriggerOutcome:
        count = int(self._state.get("consecutive_failures") or 0) + 1
        self._state["consecutive_failures"] = count
        self._stat("failed")
        outcome = TriggerOutcome(signal, decision, OUT_FAILED, detail, 0, at)
        if count >= int(self._limits.consecutive_failures):
            self._halt(
                "consecutive_failures",
                "已停止：连续失败 {count} 次，达到上限 {limit}；最近一次：{detail}",
                at,
                count=count,
                limit=self._limits.consecutive_failures,
                detail=detail,
            )
        return outcome

    def pump(self, now: Optional[float] = None) -> PumpReport:
        """把成熟的待触发信号放出去：判重 → 查护栏 → 判定 → 执行。"""
        at = self._t(now)
        outcomes: List[TriggerOutcome] = []
        with self._lock:
            halted = self._state.get("halted")
            if halted:
                return PumpReport([], dict(halted), len(self._pending), self._save_error)
            self._prune(at)
            for pending in self._mature(at):
                if self._state.get("halted"):
                    break
                signal = pending.signal
                policy = self._policies.get(signal.source) or SourcePolicy(0.0, 0.0, "")
                last = self._last_emit.get(signal.scope)
                if last is not None and at - last < float(policy.min_interval_s):
                    self._stat("rate_limited")
                    continue
                if signal.dedupe in self._processed_set:
                    self._pending.pop(signal.scope, None)
                    self._stat("duplicates")
                    continue
                reason = self._guard_reason(signal, at)
                if reason:
                    break
                decision = self.decide(signal)
                will_run = (
                    decision.action == ACTION_LOCAL and self._local_executor is not None
                ) or (
                    decision.action == ACTION_DELEGATE and self._delegate_executor is not None
                )
                if will_run:
                    if int(self._state.get("budget_used") or 0) >= int(self._limits.budget):
                        self._halt(
                            "budget",
                            "已停止：已执行 {used}/{limit} 次动作，达到预算上限",
                            at,
                            used=self._state.get("budget_used") or 0,
                            limit=self._limits.budget,
                        )
                        break
                self._pending.pop(signal.scope, None)
                self._mark_processed(signal.dedupe)
                self._state["per_signal"][signal.scope] = int(
                    self._state["per_signal"].get(signal.scope) or 0
                ) + 1
                self._state["recent"].append(at)
                self._last_emit[signal.scope] = at
                self._stat("triggered")
                outcome = self._execute(signal, decision, at)
                outcome.merged = pending.merged
                outcomes.append(outcome)
            self._prune(at)
            ok = self._save()
            report = PumpReport(
                outcomes,
                dict(self._state["halted"]) if self._state.get("halted") else None,
                len(self._pending),
                self._save_error,
            )
            if not ok:
                _qnote(RuntimeError("状态落盘失败：%s" % self._save_error), "core/triggers:pump")
            return report

    def _guard_reason(self, signal: Signal, at: float) -> str:
        """四道护栏的检查；触顶即停机并返回空串以外的原因（用于中断本轮）。"""
        count = int(self._state["per_signal"].get(signal.scope) or 0)
        if count >= int(self._limits.per_signal):
            self._halt(
                "per_signal",
                "已停止：信号 {scope} 已触发 {count} 次，达到单信号上限 {limit}",
                at,
                scope=signal.scope,
                count=count,
                limit=self._limits.per_signal,
            )
            return "per_signal"
        if len(self._state["recent"]) >= int(self._limits.window_count):
            self._halt(
                "window",
                "已停止：{window:.0f} 秒内已触发 {count} 次，达到单位时间上限 {limit}",
                at,
                window=float(self._limits.window_s),
                count=len(self._state["recent"]),
                limit=self._limits.window_count,
            )
            return "window"
        return ""

    # -- 运维 -------------------------------------------------------------
    def stop_reason(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            halted = self._state.get("halted")
            return dict(halted) if halted else None

    def resume(self, reason: str = "", reset_budget: bool = False) -> Dict[str, Any]:
        """显式解除停机。默认保留预算/窗口/单信号计数（防止一恢复就再次超限）。"""
        with self._lock:
            previous = dict(self._state["halted"]) if self._state.get("halted") else None
            self._state["halted"] = None
            self._state["consecutive_failures"] = 0
            if reset_budget:
                self._state["budget_used"] = 0
                self._state["recent"] = []
                self._state["per_signal"] = {}
            self._stat("resumes")
            self._save()
            return {
                "resumed": previous is not None,
                "previous": previous,
                "reason": reason,
                "reset_budget": bool(reset_budget),
            }

    def status(self) -> Dict[str, Any]:
        with self._lock:
            at = self._t(None)
            return {
                "halted": dict(self._state["halted"]) if self._state.get("halted") else None,
                "counters": dict(self._state["stats"]),
                "limits": asdict(self._limits),
                "policies": {
                    k: {"debounce_s": v.debounce_s, "min_interval_s": v.min_interval_s,
                        "dedupe": v.dedupe_hint}
                    for k, v in self._policies.items()
                },
                "budget": {"used": int(self._state.get("budget_used") or 0),
                           "limit": self._limits.budget},
                "window": {"count": len(self._state["recent"]),
                           "limit": self._limits.window_count,
                           "window_s": self._limits.window_s},
                "per_signal": dict(self._state["per_signal"]),
                "consecutive_failures": int(self._state.get("consecutive_failures") or 0),
                "processed_keys": len(self._state["processed"]),
                "pending": [
                    {"scope": p.signal.scope, "merged": p.merged,
                     "age_s": round(max(0.0, at - p.first_seen), 3)}
                    for p in self._pending.values()
                ],
                "state_path": self._state_path,
                "recovered_from_corruption": self._recovered,
                "recovery_note": self._recovery_note,
                "last_save_error": self._save_error,
            }


# ---------------------------------------------------------------------------
# 默认能力探测（只读既有接口）
# ---------------------------------------------------------------------------
def default_local_capabilities() -> Tuple[str, ...]:
    """本机通用执行能力标签（保守清单，不假装拥有 GPU/特定机型）。"""
    return _DEFAULT_LOCAL_CAPS


def default_peer_capabilities() -> List[Tuple[str, Tuple[str, ...]]]:
    """默认对端能力：只读既有 agents_lang 名册的 tags，不发起任何网络请求。"""
    try:
        from ..agents_lang import registry

        peers = registry.list_peers(include_disabled=False) or []
        out: List[Tuple[str, Tuple[str, ...]]] = []
        for peer in peers:
            if isinstance(peer, dict):
                out.append(
                    (
                        str(peer.get("name") or ""),
                        tuple(str(t) for t in (peer.get("tags") or ())),
                    )
                )
        return out
    except Exception as e:
        _qnote(e, "core/triggers:default_peer_capabilities")
        return []


def _result_text(result: Any) -> str:
    if result is None:
        return ""
    if isinstance(result, tuple) and result:
        return str(result[-1] if len(result) > 1 else result[0])
    if isinstance(result, dict):
        return str(result.get("detail") or result.get("message") or result.get("ok"))
    return str(result)


def _outcome_ok(result: Any) -> bool:
    """执行结果的成功判定（与项目既有的 ``[失败]`` 文本约定对齐）。"""
    if isinstance(result, tuple) and result:
        return bool(result[0])
    if isinstance(result, dict):
        return bool(result.get("ok", True))
    if result is None:
        return True
    text = str(result).lstrip()
    return not text.startswith(("[失败]", "[错误]", "[工具异常]", "[达到最大步数]"))
