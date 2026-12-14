# -*- coding: utf-8 -*-
"""进程存活探测：把「上次跑的节点还在不在」变成可判定的四态结论。

为什么不能只看 pid
------------------
pid 会被操作系统复用：重启后旧的 pid 文件还在，读到的 pid 可能正好被
另一个进程占用，于是「明明死了却显示在跑」；反过来，把 pid 当成唯一
依据又会在复用后把「在跑的」误判成残留并清掉。向 pid 发 0 号信号这种
做法在 POSIX 上是探测、在 Windows 上却是发信号，直接写必然引入平台
分支，因此本模块不碰它。

判活依据：三件可注入证据的合取
------------------------------
1. 心跳陈旧度：调用方传入 ``now`` 与记录里的 ``last_beat``，
   ``now - last_beat > stale_after`` 判 ``STALE``（久没吭声），而不是
   ``DEAD``（确定不在了）——两者语义不同，不能合并；
2. 启动指纹：记录里带 ``instance_id``（随机串）与 ``started_at``，探测时
   与调用方给出的「当前持有者」一致才认；不一致直接判 ``PID_REUSED``，
   这是对 pid 复用的**显式识别**，不是猜；
3. 锁文件持有（可选）：用 ``os.open(..., O_CREAT | O_EXCL)`` 能否独占
   创建表达「锁文件是否已存在」，两个平台语义一致，不需要平台分支。

四态与优先级
------------
``ALIVE`` / ``STALE`` / ``PID_REUSED`` / ``DEAD`` 是四个互不相同的字符串，
不能用真假值区分；``ProbeResult`` 的 ``bool()`` 被显式禁止，判活统一走
``is_usable()`` / ``is_gone()``。上游判定顺序固定为：

    记录缺失 / 损坏        -> DEAD
    启动指纹不一致          -> PID_REUSED
    锁文件不存在（确定没人持有） -> DEAD
    心跳在未来（时钟回拨）  -> STALE + clock_backwards
    心跳超过 stale_after    -> STALE
    其余                    -> ALIVE

先判指纹再判心跳：pid 复用后心跳必然是旧的，报 ``PID_REUSED`` 才能让
调用方知道该清残留，而不是只看到一个笼统的「过期」。锁排在心跳之前：
锁的「不存在」是确定性的不在场证明；锁文件残留（崩溃未清理）则会继续
走到心跳判定，由 ``STALE`` 表达「久没吭声」。

时间只由调用方传入
------------------
模块内部不读取当前时间：测试要能断言、日志要能复盘。缺 ``now`` 直接
报错，绝不默认取当前时间。

心跳写入
--------
``beat()`` 复用 ``utils.io.save_json``（同目录 tmp + fsync + ``os.replace``）
原子落盘，并按 ``min_interval`` 节流：同一 ``instance_id`` 在间隔内重复
心跳不写盘，返回 ``throttled=True``，避免高频写盘。

可见文案
--------
错误与提示一律走 i18n key ``proc.probe.*``，本模块不内联自然语言句子。

已知边界
--------
1. 锁文件是「持有见证」：崩溃留下的残留锁无法与真实持有区分，只能靠
   心跳陈旧度兜底（结论是 ``STALE`` 而不是 ``ALIVE``）；
2. 锁检查用「创建后立刻删除」实现，检查与删除之间存在极短窗口，另一个
   探测者可能同时看到「不存在」；本模块只用于观测，不承担互斥职责；
3. 不传 ``expected_instance_id`` / ``expected_started_at`` 时无法识别
   pid 复用，证据里记 ``identity="unchecked"``；
4. 两台设备时钟不同步时，跨设备的 ``now - last_beat`` 会失真——本模块
   不做跨设备时钟对齐；
5. 使用契约：持有者应先创建锁文件、再 ``beat()``；否则启动瞬间可能被
   另一个探测者看到 ``lock_free`` 而误判 ``DEAD``。
"""
import json
import math
import os

from ..quiet import note as _qnote
from ..utils.io import save_json

#: 四态取值。刻意使用字符串而不是布尔/枚举真值，避免 ``if state:`` 误判。
ALIVE = "alive"
STALE = "stale"
PID_REUSED = "pid_reused"
DEAD = "dead"
STATES = (ALIVE, STALE, PID_REUSED, DEAD)

#: 心跳记录自身的 schema 标识与版本。
PROBE_SCHEMA = "xlly.process.probe"
PROBE_VERSION = 1

#: 默认心跳陈旧阈值（秒）；调用方应显式传值。
DEFAULT_STALE_AFTER = 30.0

#: 启动时间比较容差：只吸收浮点表示误差，不放宽「指纹必须一致」。
START_TOLERANCE = 1e-6


#: 用户可见文案词条块。结构与 `xlly_harness.i18n._MESSAGES` 一致；导入时按
#: key/语种 `setdefault` 补进 `i18n._MESSAGES`（只补缺、不覆盖官方译文），并
#: 已在 `i18n_registry.LOCAL_CATALOGS` 登记，⑤ 才不会把已译 key 判成未定义。
#: 注：其余 `proc.probe.*` 仍走动态 `message_key`，属 ⑤ 的盲区，另行收口。
I18N_TERMS = {
    "proc.probe.error.use_is_usable": {
        "zh": "ProbeResult 不支持 bool() 判活，请改用 is_usable() / is_gone()",
        "en": "ProbeResult does not support bool(); use is_usable() / is_gone()",
        "ja": "ProbeResult は bool() による判定に対応していません。is_usable() / is_gone() を使用してください",
        "ko": "ProbeResult은(는) bool() 판정을 지원하지 않습니다. is_usable() / is_gone()을 사용하세요",
        "es": "ProbeResult no admite bool(); use is_usable() / is_gone()",
        "fr": "ProbeResult ne prend pas en charge bool() ; utilisez is_usable() / is_gone()",
        "de": "ProbeResult unterstützt bool() nicht; verwenden Sie is_usable() / is_gone()",
        "ru": "ProbeResult не поддерживает bool(); используйте is_usable() / is_gone()",
        "pt": "ProbeResult não oferece bool(); use is_usable() / is_gone()",
        "zh-TW": "ProbeResult 不支援 bool() 判斷，請改用 is_usable() / is_gone()",
    },
}


def _register_terms():
    """把 ``I18N_TERMS`` 补进 ``i18n._MESSAGES``（缺 key / 缺语种才补）。"""
    try:
        from .. import i18n as _i18n
        catalog = getattr(_i18n, "_MESSAGES", None)
        if not isinstance(catalog, dict):
            return
        for key, item in I18N_TERMS.items():
            slot = catalog.setdefault(key, {})
            if isinstance(slot, dict):
                for lang, text in item.items():
                    slot.setdefault(lang, text)
    except Exception:                                       # noqa: BLE001
        return


_register_terms()


# ------------------------------------------------------------------ 文案
def _t(key, **kw):
    """取 i18n 文案；i18n 不可用时退回 key（不伪造自然语言）。"""
    try:
        from ..i18n import t

        return t(key, **kw)
    except Exception as e:                                      # noqa: BLE001
        _qnote(e, "process_probe:i18n")
        return key


class ProbeError(ValueError):
    """入参不合法（缺 ``now`` / 阈值非正 / 路径为空等）。

    ``message_key`` 是 ``proc.probe.error.*`` 下的 i18n key，调用方可直接
    拿去本地化；``str(exc)`` 也由该 key 生成，不在代码里写死句子。
    """

    def __init__(self, message_key, message_args=None):
        self.message_key = str(message_key)
        self.message_args = dict(message_args or {})
        super().__init__(_t(self.message_key, **self.message_args))


# ------------------------------------------------------------------ 结果
class ProbeResult:
    """一次探测的结论。

    禁止用 ``bool()`` 判活：四个状态都是非空字符串，默认真值全是 True，
    ``STALE`` 会被当成「可用」。这里让 ``bool()`` 直接报错，强制调用方
    使用语义方法：
      * :meth:`is_usable` —— 只有 ``ALIVE`` 为 True；
      * :meth:`is_gone`   —— ``DEAD`` / ``PID_REUSED`` 为 True；
      * :meth:`is_stale`  —— 只有 ``STALE`` 为 True。
    """

    __slots__ = ("state", "reason", "message_key", "message_args",
                 "message", "evidence")

    def __init__(self, state, reason, message_key, evidence=None,
                 message_args=None):
        self.state = str(state)
        self.reason = str(reason)
        self.message_key = str(message_key)
        self.message_args = dict(message_args or {})
        self.message = _t(self.message_key, **self.message_args)
        self.evidence = dict(evidence or {})

    def is_usable(self):
        return self.state == ALIVE

    def is_gone(self):
        return self.state in (DEAD, PID_REUSED)

    def is_stale(self):
        return self.state == STALE

    def __bool__(self):
        raise TypeError(_t("proc.probe.error.use_is_usable"))

    def __repr__(self):
        return "ProbeResult(state=%r, reason=%r)" % (self.state, self.reason)

    def to_dict(self):
        return {
            "state": self.state,
            "reason": self.reason,
            "message_key": self.message_key,
            "message_args": dict(self.message_args),
            "message": self.message,
            "evidence": dict(self.evidence),
            "usable": self.is_usable(),
            "gone": self.is_gone(),
            "stale": self.is_stale(),
        }


# ------------------------------------------------------------------ 校验
def _num(value):
    """有限数值 -> float；其余（含数字字符串 / bool / NaN / inf）-> None。

    刻意不接受 ``"5"`` 这类可强制转换的字符串：时间与阈值必须由调用方
    用真正的数值传入，否则「传错类型」会被静默吸收成合法输入。
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    num = float(value)
    return num if math.isfinite(num) else None


def _require_now(now):
    if now is None:
        raise ProbeError("proc.probe.error.missing_now")
    value = _num(now)
    if value is None:
        raise ProbeError("proc.probe.error.bad_now", {"value": repr(now)})
    return value


def _require_stale_after(value):
    num = _num(value)
    if num is None or num <= 0:
        raise ProbeError("proc.probe.error.bad_stale_after",
                         {"value": repr(value)})
    return num


def _require_min_interval(value):
    num = _num(value)
    if num is None or num < 0:
        raise ProbeError("proc.probe.error.bad_min_interval",
                         {"value": repr(value)})
    return num


def _require_started_at(value, key="proc.probe.error.bad_started_at"):
    num = _num(value)
    if num is None:
        raise ProbeError(key, {"value": repr(value)})
    return num


def _require_path(path):
    if not isinstance(path, str) or not path.strip():
        raise ProbeError("proc.probe.error.bad_path", {"value": repr(path)})
    return path


def _require_instance_id(instance_id,
                         key="proc.probe.error.bad_instance"):
    if not isinstance(instance_id, str) or not instance_id.strip():
        raise ProbeError(key, {"value": repr(instance_id)})
    return instance_id


def _require_pid(pid):
    if pid is None:
        return None
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        raise ProbeError("proc.probe.error.bad_pid", {"value": repr(pid)})
    return pid


# ------------------------------------------------------------------ 读盘
def _read_record(path):
    """返回 ``(record, error_token)``；不存在 -> ``(None, "")``。"""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return None, ""
    except (OSError, ValueError) as e:
        return None, "unreadable:%s" % type(e).__name__
    if not isinstance(data, dict):
        return None, "not_an_object"
    return data, ""


def _record_problem(record):
    """记录字段是否齐备；返回机器 token（空串 = 可用）。"""
    schema = record.get("schema")
    if schema is not None and schema != PROBE_SCHEMA:
        return "schema_mismatch"
    instance_id = record.get("instance_id")
    if not isinstance(instance_id, str) or not instance_id:
        return "instance_id_missing"
    if _num(record.get("last_beat")) is None:
        return "last_beat_invalid"
    if _num(record.get("started_at")) is None:
        return "started_at_invalid"
    return ""


# ------------------------------------------------------------------ 锁
def _lock_state(lock_path):
    """``held`` = 文件已存在；``free`` = 独占创建成功（随后立即清理）。"""
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return "held"
    except OSError as e:
        raise ProbeError("proc.probe.error.lock_unreadable",
                         {"path": lock_path, "why": type(e).__name__})
    try:
        os.close(fd)
    except OSError as e:                                        # noqa: BLE001
        _qnote(e, "process_probe:lock_close")
    try:
        os.remove(lock_path)
    except OSError as e:                                        # noqa: BLE001
        _qnote(e, "process_probe:lock_remove")
    return "free"


# ------------------------------------------------------------------ 判定
def _evidence(record, *, now, stale_after, expected_instance_id,
              expected_started_at, lock_state, lock_path, record_path,
              record_error=""):
    last_beat = _num(record.get("last_beat")) if record else None
    started_at = _num(record.get("started_at")) if record else None
    age = (now - last_beat) if last_beat is not None else None
    return {
        "record_path": record_path,
        "now": now,
        "stale_after": stale_after,
        "last_beat": last_beat,
        "heartbeat_age": age,
        "clock_backwards": bool(age is not None and age < 0),
        "instance_expected": expected_instance_id,
        "instance_actual": (record.get("instance_id") if record else None),
        "started_at_expected": expected_started_at,
        "started_at_actual": started_at,
        "identity": "unchecked",
        "lock": lock_state,
        "lock_path": lock_path,
        "pid": (record.get("pid") if record else None),
        "record_error": record_error,
        "detail": "",
    }


def _result(state, reason, message_key, evidence, message_args=None):
    return ProbeResult(state, reason, message_key, evidence, message_args)


def _identity_mismatch(record, expected_instance_id, expected_started_at,
                       evidence):
    """返回 ``(kind, args)``；一致或未提供期望时返回 ``("", {})``。"""
    if expected_instance_id is not None:
        actual = record.get("instance_id")
        if actual != expected_instance_id:
            evidence["identity"] = "instance_mismatch"
            return "instance_mismatch", {"expected": expected_instance_id,
                                         "actual": str(actual)}
    if expected_started_at is not None:
        actual_start = _num(record.get("started_at"))
        if (actual_start is None
                or abs(actual_start - expected_started_at) > START_TOLERANCE):
            evidence["identity"] = "started_at_mismatch"
            return "started_at_mismatch", {"expected": expected_started_at,
                                           "actual": actual_start}
    if (expected_instance_id is not None
            or expected_started_at is not None):
        evidence["identity"] = "match"
    return "", {}


def _evaluate(record, *, now, stale_after, expected_instance_id,
              expected_started_at, lock_state, lock_path, record_path,
              record_error=""):
    """纯判定：不读盘、不取时间，全部证据由入参给出。"""
    evidence = _evidence(
        record, now=now, stale_after=stale_after,
        expected_instance_id=expected_instance_id,
        expected_started_at=expected_started_at,
        lock_state=lock_state, lock_path=lock_path,
        record_path=record_path, record_error=record_error)
    if record_error:
        evidence["detail"] = record_error
        return _result(DEAD, "record_corrupt",
                       "proc.probe.dead.record_corrupt", evidence,
                       {"path": record_path, "why": record_error})
    if record is None:
        return _result(DEAD, "record_missing",
                       "proc.probe.dead.record_missing", evidence,
                       {"path": record_path})
    problem = _record_problem(record)
    if problem:
        evidence["detail"] = problem
        return _result(DEAD, "record_corrupt",
                       "proc.probe.dead.record_corrupt", evidence,
                       {"path": record_path, "why": problem})
    kind, args = _identity_mismatch(record, expected_instance_id,
                                    expected_started_at, evidence)
    if kind:
        return _result(PID_REUSED, kind, "proc.probe.pid_reused",
                       evidence, args)
    if lock_state == "free":
        return _result(DEAD, "lock_free", "proc.probe.dead.lock_free",
                       evidence, {"path": lock_path})
    age = evidence["heartbeat_age"]
    if age < 0:
        return _result(STALE, "clock_backwards",
                       "proc.probe.stale_clock_backwards", evidence,
                       {"age": "%.3f" % age,
                        "last_beat": "%.3f" % evidence["last_beat"]})
    if age > stale_after:
        return _result(STALE, "heartbeat_stale", "proc.probe.stale",
                       evidence,
                       {"age": "%.3f" % age, "stale": "%.3f" % stale_after})
    return _result(ALIVE, "heartbeat_fresh", "proc.probe.alive", evidence,
                   {"age": "%.3f" % age})


# ------------------------------------------------------------------ 对外
def probe(path, *, now=None, stale_after=DEFAULT_STALE_AFTER,
          expected_instance_id=None, expected_started_at=None,
          check_lock=False, lock_path=""):
    """读取 ``path`` 处的心跳记录并给出四态结论（不修改记录）。

    :param now: 当前时间（秒），**必传**；模块不读系统时钟。
    :param stale_after: 心跳陈旧阈值（秒），必须为正数。
    :param expected_instance_id: 期望的持有者实例标识；不一致判 ``PID_REUSED``。
    :param expected_started_at: 期望的启动时间；不一致判 ``PID_REUSED``。
    :param check_lock: 是否检查锁文件是否存在（存在 = 仍被持有）。
    :param lock_path: 锁文件路径；为空时取 ``path + ".lock"``。
    """
    target = _require_path(path)
    now_value = _require_now(now)
    stale_value = _require_stale_after(stale_after)
    expect_instance = None
    if expected_instance_id is not None:
        expect_instance = _require_instance_id(
            expected_instance_id, "proc.probe.error.bad_expected_instance")
    expect_start = None
    if expected_started_at is not None:
        expect_start = _require_started_at(
            expected_started_at, "proc.probe.error.bad_started_at")
    record, error = _read_record(target)
    lock_target = (str(lock_path or (target + ".lock"))
                   if check_lock else "")
    lock_state = "unchecked"
    usable_record = (record is not None and not error
                     and not _record_problem(record))
    if check_lock and usable_record:
        lock_state = _lock_state(lock_target)
    return _evaluate(record, now=now_value, stale_after=stale_value,
                     expected_instance_id=expect_instance,
                     expected_started_at=expect_start,
                     lock_state=lock_state, lock_path=lock_target,
                     record_path=target, record_error=error)


def _beat_dict(*, ok, written, throttled, reason, message_key, path,
               instance_id, started_at, last_beat, previous_beat,
               previous_instance, detail="", message_args=None):
    args = dict(message_args or {})
    return {
        "ok": bool(ok),
        "written": bool(written),
        "throttled": bool(throttled),
        "reason": str(reason),
        "message_key": str(message_key),
        "message_args": args,
        "message": _t(message_key, **args),
        "path": str(path),
        "instance_id": str(instance_id),
        "started_at": _num(started_at),
        "last_beat": _num(last_beat),
        "previous_last_beat": _num(previous_beat),
        "previous_instance_id": str(previous_instance or ""),
        "detail": str(detail or ""),
    }


def beat(path, instance_id, now=None, *, started_at=None, pid=None,
         min_interval=0.0, extra=None):
    """写一次心跳（原子写 + 同实例节流）。

    返回字典：``ok`` / ``written`` / ``throttled`` / ``reason`` 与实际写入的
    ``started_at``、``last_beat``。同一 ``instance_id`` 在 ``min_interval``
    内重复调用不写盘，``throttled=True``，``last_beat`` 保持旧值。
    """
    target = _require_path(path)
    iid = _require_instance_id(instance_id)
    now_value = _require_now(now)
    min_value = _require_min_interval(min_interval)
    start_value = (None if started_at is None
                   else _require_started_at(started_at))
    pid_value = _require_pid(pid)
    if extra is not None and not isinstance(extra, dict):
        raise ProbeError("proc.probe.error.bad_extra",
                         {"value": repr(extra)})
    previous, _error = _read_record(target)
    previous_beat = None
    previous_instance = ""
    previous_start = None
    if (isinstance(previous, dict)
            and previous.get("schema") in (None, PROBE_SCHEMA)):
        previous_beat = _num(previous.get("last_beat"))
        previous_instance = str(previous.get("instance_id") or "")
        previous_start = _num(previous.get("started_at"))
    gap = (now_value - previous_beat) if previous_beat is not None else None
    if (previous_instance == iid and gap is not None
            and 0 <= gap < min_value):
        return _beat_dict(
            ok=True, written=False, throttled=True, reason="throttled",
            message_key="proc.probe.beat.throttled", path=target,
            instance_id=iid, started_at=previous_start,
            last_beat=previous_beat, previous_beat=previous_beat,
            previous_instance=previous_instance,
            message_args={"interval": "%.3f" % min_value})
    if start_value is None:
        if previous_instance == iid and previous_start is not None:
            start_value = previous_start
        else:
            start_value = now_value
    record = {
        "schema": PROBE_SCHEMA,
        "version": PROBE_VERSION,
        "instance_id": iid,
        "started_at": start_value,
        "last_beat": now_value,
        "pid": pid_value if pid_value is not None else os.getpid(),
    }
    if extra:
        record["extra"] = dict(extra)
    ok, why = save_json(os.path.abspath(target), record)
    if not ok:
        return _beat_dict(
            ok=False, written=False, throttled=False, reason="write_failed",
            message_key="proc.probe.beat.write_failed", path=target,
            instance_id=iid, started_at=start_value, last_beat=previous_beat,
            previous_beat=previous_beat, previous_instance=previous_instance,
            detail=str(why or ""),
            message_args={"why": str(why or "")})
    return _beat_dict(
        ok=True, written=True, throttled=False, reason="written",
        message_key="proc.probe.beat.ok", path=target, instance_id=iid,
        started_at=start_value, last_beat=now_value,
        previous_beat=previous_beat, previous_instance=previous_instance)
