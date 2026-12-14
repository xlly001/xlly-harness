# -*- coding: utf-8 -*-
"""会话级租约：跨进程 / 跨设备的「唯一写者」仲裁。

为什么需要它
------------
笔记本跑到一半、云服务器又接着跑同一个会话，或两台设备几乎同时恢复同一个
检查点——现有实现里两边都会以为自己是唯一写者，写入互相覆盖。本模块用一份
落盘租约把「谁可以写」变成可判定的问题：

  * 租约仍有效 → 拒绝，并把当前持有者与到期时间告知调用方；
  * 租约已过期 → 允许接管，``epoch + 1``（与 ``session_manager`` 的 fencing
    语义同向）；
  * 时钟 / 文件异常 → 一律拒绝（fail-closed），绝不猜测。

原子性与四端
------------
  * 租约记录：``utils.io.save_json``（同目录 tmp + fsync + ``os.replace``）。
    POSIX 与 Windows 上 ``os.replace`` 都是原子的「换名」操作，读方只会看到
    旧记录或新记录，不会看到半截 JSON。
  * 临界区：租约旁的 ``.guard`` 文件 + 操作系统级排他锁。POSIX 用
    ``fcntl.flock``；Windows 没有 ``fcntl``，用标准库 ``msvcrt.locking``
    （对文件前 1 字节加 ``LK_NBLCK``）。两者都由**内核**保证同一时刻只有
    一个持有者；进程被杀时锁由内核释放，因此不存在需要「猜」的陈旧锁。
    两者都不可用时拒绝（fail-closed），不退回「创建即认为赢」的猜测。
  * 跨进程可见：状态只存在文件里，判定不依赖内存缓存。

时钟回拨的兜底
--------------
租约同时记录墙钟（``acquired_at / expires_at / heartbeat``）、本机单调量
（``mono``）与主机名。判定过期时取两者中更保守的结论：

  * 同主机：``elapsed = monotonic() - mono``。墙钟回拨只影响展示，不能让租约
    变长——单调量超过 ttl 就判过期；
  * 跨主机：单调量不可比，只信墙钟；墙钟早于心跳超过容差即视为异常并拒绝，
    不允许在无法兜底时接管。

接管安全
--------
接管成功后调用 ``checkpoint_bundle.compute_unresumable()`` 读取上一持有者的
``cursor.inflight_tools``（口径完全沿用该模块，本模块不改写、不重解释）。
存在在途工具时 ``needs_confirmation=True``，调用方不得直接续跑。未提供快照
时同样按「无法判定」处理（fail-closed），要求人工确认。

可见文案
--------
面向用户的文案一律经 ``xlly_harness.i18n.t`` 取 ``lease.*`` key，本模块不
内联自然语言句子；key 清单见交付物 ``I18N-KEYS.md``。

已知边界（什么情况下仍可能误判自己是唯一写者）
--------------------------------------------
1. 绕过本模块直接写会话文件的组件（本模块无法拦截）；
2. NFS / SMB 等网络文件系统不保证 ``flock`` / ``msvcrt`` 语义；
3. 两台不同机器使用同一主机名（``mono`` 会被误当成可比）；
4. 调用方在两次写入之间不调用 ``assert_writable()``，租约被接管后仍会写；
5. 进程被 SIGSTOP 暂停超过 ttl，恢复后到下一次 renew 之前的写入不受保护。
详见交付物 ``REPORT.md``「残余风险」。
"""
from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import re
import socket
import tempfile
import time
from typing import Optional

from ..quiet import note as _qnote
from ..utils.io import save_json

#: 租约记录自身的 schema 标识。
LEASE_SCHEMA = "xlly.session.lease"
LEASE_VERSION = 1

#: 默认租期（秒）与下限；续约按「当前时间 + ttl」滑动。
DEFAULT_TTL = 120.0
MIN_TTL = 1.0

#: 墙钟容差：判定「仍有效」时多给一点余量，避免同主机轻微漂移导致误抢。
CLOCK_TOLERANCE = 5.0

#: 到期宽限：单调量是精确的，只留极小的执行抖动余量。
EXPIRY_GRACE = 0.05

#: 临界区守卫的最长等待；超时即拒绝（fail-closed），不无限重试。
LOCK_TIMEOUT = 2.0
LOCK_POLL = 0.01

#: 租约记录必须携带的字段（需求口径，额外字段见模块说明）。
REQUIRED_FIELDS = ("session_id", "owner", "epoch", "acquired_at",
                   "expires_at", "heartbeat")

_SAFE_NAME = re.compile(r"[^0-9A-Za-z._-]+")


# ------------------------------------------------------------------ 小工具
def _t(key, **kw):
    """取 i18n 文案；i18n 不可用时退回 key（不伪造自然语言）。"""
    try:
        from ..i18n import t

        return t(key, **kw)
    except Exception as e:                                      # noqa: BLE001
        _qnote(e, "session_lease:i18n")
        return key


def _num_of(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int_of(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _fmt_ts(ts) -> str:
    sec = _num_of(ts)
    if sec is None:
        return "-"
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(sec))
    except (OSError, OverflowError, ValueError):
        return "%.3f" % sec


def _default_root() -> str:
    """默认租约目录：跟随 ``config.SESSION_DIR``，否则退回临时目录。"""
    try:
        from .. import config as _cfg

        base = str(getattr(_cfg, "SESSION_DIR", "") or "")
        if base:
            return os.path.join(base, "leases")
    except Exception as e:                                      # noqa: BLE001
        _qnote(e, "session_lease:default_root")
    return os.path.join(tempfile.gettempdir(), "xlly-leases")


def lease_path(session_id: str, *, root: str = "") -> str:
    """会话 id → 租约文件路径（安全文件名 + 短哈希，避免不同 id 撞名）。"""
    sid = str(session_id or "")
    name = _SAFE_NAME.sub("_", sid).strip("._-")[:60] or "session"
    digest = hashlib.sha1(sid.encode("utf-8")).hexdigest()[:8]
    return os.path.join(str(root or _default_root()),
                        "session-%s-%s.lease" % (name, digest))


def _clock(now=None, mono=None, host=None) -> dict:
    return {
        "now": float(now if now is not None else time.time()),
        "mono": float(mono if mono is not None else time.monotonic()),
        "host": str(host if host is not None else socket.gethostname()),
    }


# ------------------------------------------------------------------ 排他锁
class _LockBusy(RuntimeError):
    """守卫争用超时，或本平台没有可用的排他锁实现（fail-closed）。"""


def _lock_fd(fd) -> Optional[bool]:
    """非阻塞排他锁：True=拿到，False=被占，None=无可用后端。"""
    try:
        import fcntl
    except ImportError:
        fcntl = None
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError as e:
            if getattr(e, "errno", None) in (errno.EACCES, errno.EAGAIN,
                                             getattr(errno, "EWOULDBLOCK", -1)):
                return False
            raise
    try:
        import msvcrt
    except ImportError:
        return None
    try:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


def _unlock_fd(fd) -> None:
    try:
        import fcntl
    except ImportError:
        fcntl = None
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError as e:
            _qnote(e, "session_lease:unlock")
        return
    try:
        import msvcrt
    except ImportError:
        return
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    except OSError as e:
        _qnote(e, "session_lease:unlock")


class _FileLock:
    """租约状态转换的跨进程互斥（内核锁，进程死亡自动释放）。"""

    def __init__(self, path: str, timeout: float = LOCK_TIMEOUT,
                 poll: float = LOCK_POLL):
        self.path = str(path)
        self.timeout = max(0.0, float(timeout))
        self.poll = max(0.001, float(poll))
        self._fd = None

    def __enter__(self):
        try:
            fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        except OSError as e:
            raise _LockBusy("无法打开租约守卫 %s：%s" % (self.path, e))
        self._fd = fd
        try:
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"\0")
            os.lseek(fd, 0, os.SEEK_SET)
        except OSError as e:
            os.close(fd)
            self._fd = None
            raise _LockBusy("初始化租约守卫失败：%s" % e)
        deadline = time.monotonic() + self.timeout
        while True:
            state = _lock_fd(fd)
            if state is True:
                return self
            if state is None:
                os.close(fd)
                self._fd = None
                raise _LockBusy("本平台无可用排他锁实现（fcntl/msvcrt 均不可用）")
            if time.monotonic() >= deadline:
                os.close(fd)
                self._fd = None
                raise _LockBusy("租约守卫争用超时（%.2fs）" % self.timeout)
            time.sleep(self.poll)

    def __exit__(self, exc_type, exc, tb):
        if self._fd is not None:
            _unlock_fd(self._fd)
            try:
                os.close(self._fd)
            except OSError as e:
                _qnote(e, "session_lease:close_guard")
            self._fd = None
        return False


# ------------------------------------------------------------------ 记录读写
def _read_record(path: str):
    """返回 ``(record, error)``：不存在 → ``(None, "")``；坏文件 → 错误串。"""
    if not os.path.exists(path):
        return None, ""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None, ""
    except (OSError, ValueError) as e:
        return None, "读取租约失败：%s: %s" % (type(e).__name__, e)
    if not isinstance(data, dict):
        return None, "租约记录不是 JSON 对象"
    return data, ""


def _write_record(path: str, record: dict):
    """原子写租约；返回 ``(ok, why)``，失败必须显式带出原因。"""
    ok, why = save_json(os.path.abspath(path), record)
    return bool(ok), str(why or "")


def _validate_record(rec: dict) -> str:
    if not isinstance(rec, dict):
        return "租约记录不是对象"
    schema = rec.get("schema")
    if schema not in (None, LEASE_SCHEMA):
        return "租约 schema 不匹配：%r" % (schema,)
    if not isinstance(rec.get("session_id"), str) or not rec.get("session_id"):
        return "租约缺少 session_id"
    if not isinstance(rec.get("owner"), str) or not rec.get("owner"):
        return "租约缺少 owner"
    epoch = rec.get("epoch")
    if not isinstance(epoch, int) or isinstance(epoch, bool) or epoch < 1:
        return "租约 epoch 不合法：%r" % (epoch,)
    for key in ("acquired_at", "expires_at", "heartbeat"):
        if _num_of(rec.get(key)) is None:
            return "租约 %s 不是数值：%r" % (key, rec.get(key))
    ttl = _num_of(rec.get("ttl"))
    if ttl is None or not math.isfinite(ttl) or ttl < MIN_TTL:
        return "租约 ttl 不合法：%r" % (rec.get("ttl"),)
    if float(rec["expires_at"]) < float(rec["acquired_at"]):
        return "租约到期时间早于获取时间"
    return ""


def _evaluate(rec: dict, clock: dict, tolerance: float):
    """给出 ``(state, reason, detail)``；state ∈ free/held/expired/anomaly。"""
    if not (math.isfinite(clock["now"]) and math.isfinite(clock["mono"])):
        return "anomaly", "clock", "墙钟或单调量不是有限值"
    bad = _validate_record(rec)
    if bad:
        return "anomaly", "corrupt", bad
    now = clock["now"]
    mono = clock["mono"]
    host = clock["host"]
    heartbeat = float(rec["heartbeat"])
    expires = float(rec["expires_at"])
    ttl = float(rec["ttl"])
    wall_back = now < heartbeat - tolerance
    same_host = str(rec.get("host") or "") == host
    mono_anchor = _num_of(rec.get("mono"))
    if same_host and mono is not None and mono_anchor is not None:
        elapsed = mono - mono_anchor
        if elapsed < -tolerance:
            return ("anomaly", "mono_regress",
                    "本机单调量早于租约锚点 %.3fs" % elapsed)
        mono_alive = elapsed < ttl + EXPIRY_GRACE
        if wall_back:
            if mono_alive:
                return ("held", "wall_rollback",
                        "墙钟回拨 %.3fs，按单调量判定仍持有" % (heartbeat - now))
            return ("expired", "wall_rollback_expired",
                    "墙钟回拨，但单调量已超出 ttl（不回拨延长租约）")
        if not mono_alive:
            return ("expired", "mono_expired",
                    "单调量已超出 ttl（墙钟不可信）")
        if now >= expires + tolerance:
            return "expired", "expired", "已过到期时间"
        return "held", "held", ""
    if wall_back:
        return ("anomaly", "clock_rollback",
                "墙钟早于心跳 %.3fs，且无本机单调量可兜底" % (heartbeat - now))
    if now >= expires + tolerance:
        return "expired", "expired", "已过到期时间"
    return "held", "held", ""


def _summary(rec: dict) -> dict:
    return {
        "holder": str(rec.get("owner") or ""),
        "epoch": _int_of(rec.get("epoch"), 0),
        "acquired_at": _num_of(rec.get("acquired_at")),
        "expires_at": _num_of(rec.get("expires_at")),
        "heartbeat": _num_of(rec.get("heartbeat")),
        "ttl": _num_of(rec.get("ttl")),
        "host": str(rec.get("host") or ""),
        "record": dict(rec),
    }


# ------------------------------------------------------------------ 结果构造
def _base(status: str, ok: bool, reason: str) -> dict:
    return {
        "ok": bool(ok),
        "status": status,
        "reason": reason,
        "message_key": "",
        "message_args": {},
        "message": "",
        "detail": "",
        "fail_closed": False,
        "needs_confirmation": False,
        "inflight_tools": [],
    }


def _with_message(res: dict, key: str, args=None) -> dict:
    res["message_key"] = key
    res["message_args"] = dict(args or {})
    res["message"] = _t(key, **(args or {}))
    return res


def _ok(status: str, reason: str, key: str, *, fields=None, args=None) -> dict:
    res = _base(status, True, reason)
    res.update(fields or {})
    return _with_message(res, key, args)


def _fail(status: str, reason: str, key: str, *, detail: str = "",
          fail_closed: bool = False, fields=None, args=None) -> dict:
    res = _base(status, False, reason)
    res["detail"] = detail
    res["fail_closed"] = bool(fail_closed)
    res.update(fields or {})
    return _with_message(res, key, args)


# ------------------------------------------------------------------ 接管计划
def takeover_plan(snapshot) -> dict:
    """读取上一持有者的 inflight 工具（口径来自 ``checkpoint_bundle``）。

    ``snapshot`` 可以是 ``SessionSnapshot.to_dict()`` 也可以是便携检查点包。
    未提供快照 = 无法判定 → ``needs_confirmation=True``（fail-closed）。
    """
    if snapshot is None:
        return {
            "needs_confirmation": True,
            "inflight_tools": [],
            "detail": {},
            "why": "未提供检查点快照，无法判定上一持有者的在途工具，需人工确认",
        }
    try:
        from . import checkpoint_bundle as _ck

        rows = _ck.compute_unresumable(snapshot)
    except Exception as e:                                      # noqa: BLE001
        return {
            "needs_confirmation": True,
            "inflight_tools": [],
            "detail": {},
            "why": "检查点无法解析（%s: %s），按需人工确认处理"
                   % (type(e).__name__, e),
        }
    for row in rows or []:
        if str(row.get("kind") or "") != "inflight_tool":
            continue
        items = [str(x) for x in (row.get("items") or [])]
        return {
            "needs_confirmation": bool(items),
            "inflight_tools": items,
            "detail": dict(row),
            "why": "" if items else "",
        }
    return {"needs_confirmation": False, "inflight_tools": [], "detail": {},
            "why": ""}


# ------------------------------------------------------------------ 只读检查
def inspect(path: str, *, now=None, mono=None, host=None,
            tolerance: float = CLOCK_TOLERANCE) -> dict:
    """读取并判定租约当前状态（不修改文件）。"""
    clock = _clock(now, mono, host)
    rec, err = _read_record(os.path.abspath(str(path)))
    if err:
        out = {"state": "anomaly", "reason": "corrupt", "detail": err}
        out.update({"holder": "", "epoch": 0, "acquired_at": None,
                    "expires_at": None, "heartbeat": None, "ttl": None,
                    "host": "", "record": None})
        return out
    if rec is None:
        out = {"state": "free", "reason": "free", "detail": ""}
        out.update({"holder": "", "epoch": 0, "acquired_at": None,
                    "expires_at": None, "heartbeat": None, "ttl": None,
                    "host": "", "record": None})
        return out
    state, reason, detail = _evaluate(rec, clock, float(tolerance))
    out = _summary(rec)
    out.update({"state": state, "reason": reason, "detail": detail})
    return out


def check_write(path: str, session_id: str, owner: str, epoch: int, *,
                now=None, mono=None, host=None,
                tolerance: float = CLOCK_TOLERANCE) -> dict:
    """写前闸门：只有「仍持有 + owner/epoch 匹配」才允许写。"""
    info = inspect(path, now=now, mono=mono, host=host, tolerance=tolerance)
    same_owner = str(info.get("holder") or "") == str(owner or "")
    same_epoch = _int_of(info.get("epoch"), 0) == _int_of(epoch, 0)
    if info["state"] == "held" and same_owner and same_epoch:
        return {"ok": True, "reason": "held", "detail": "",
                "holder": info["holder"], "epoch": info["epoch"],
                "expires_at": info["expires_at"],
                "message_key": "lease.write_allowed",
                "message": _t("lease.write_allowed")}
    if info["state"] == "held" and not same_epoch:
        reason, key = "fenced", "lease.error.fenced"
    elif info["state"] == "held":
        reason, key = "not_owner", "lease.error.not_owner"
    elif info["state"] == "expired":
        reason, key = "expired", "lease.error.expired"
    elif info["state"] == "free":
        reason, key = "free", "lease.error.released"
    else:
        reason, key = "corrupt", "lease.error.corrupt"
    return _fail("denied", reason, key,
                 detail="owner=%s epoch=%r holder=%s disk_epoch=%r"
                        % (owner, epoch, info.get("holder"), info.get("epoch")),
                 fail_closed=(reason == "corrupt"),
                 fields={"holder": info.get("holder"),
                         "epoch": info.get("epoch"),
                         "expires_at": info.get("expires_at")},
                 args={"own": _int_of(epoch, 0),
                       "disk": _int_of(info.get("epoch"), 0),
                       "holder": info.get("holder") or "-",
                       "why": info.get("detail") or reason,
                       "epoch": _int_of(info.get("epoch"), 0)})


# ------------------------------------------------------------------ 获取
def _acquire_locked(path: str, session_id: str, owner: str, ttl: float,
                    snapshot, clock: dict, tolerance: float) -> dict:
    info = inspect(path, now=clock["now"], mono=clock["mono"],
                   host=clock["host"], tolerance=tolerance)
    state = info["state"]
    if state == "anomaly":
        if info["reason"] == "corrupt":
            return _fail("denied", "corrupt", "lease.error.corrupt",
                         detail=info["detail"], fail_closed=True,
                         args={"why": info["detail"]})
        return _fail("denied", "clock", "lease.error.clock",
                     detail=info["detail"], fail_closed=True,
                     fields={"holder": info.get("holder", ""),
                             "expires_at": info.get("expires_at")},
                     args={"why": info["detail"] or info["reason"]})
    if state == "held":
        expires = info.get("expires_at")
        return _fail(
            "denied", "held", "lease.denied.held",
            detail="owner=%s expires_at=%r epoch=%r"
                   % (info["holder"], expires, info["epoch"]),
            fields={"holder": info["holder"], "expires_at": expires,
                    "epoch": info["epoch"]},
            args={"session": session_id, "owner": info["holder"],
                  "expires": _fmt_ts(expires), "epoch": info["epoch"]})
    previous = info.get("record") or {}
    takeover = state == "expired"
    new_epoch = (_int_of(previous.get("epoch"), 1) + 1) if takeover else 1
    plan = takeover_plan(snapshot) if takeover else {
        "needs_confirmation": False, "inflight_tools": [], "detail": {},
        "why": ""}
    record = {
        "schema": LEASE_SCHEMA,
        "version": LEASE_VERSION,
        "session_id": session_id,
        "owner": owner,
        "epoch": new_epoch,
        "acquired_at": round(clock["now"], 3),
        "expires_at": round(clock["now"] + ttl, 3),
        "heartbeat": round(clock["now"], 3),
        "ttl": round(ttl, 3),
        "host": clock["host"],
        "mono": round(clock["mono"], 6),
        "pid": os.getpid(),
    }
    if takeover:
        record["previous_owner"] = str(previous.get("owner") or "")
        record["previous_epoch"] = _int_of(previous.get("epoch"), 0)
    ok, why = _write_record(path, record)
    if not ok:
        return _fail("denied", "write_failed", "lease.error.write",
                     detail="租约写入失败：%s" % (why or "未知错误"),
                     fail_closed=True,
                     args={"why": why or "未知错误"})
    fields = {
        "session_id": session_id,
        "owner": owner,
        "holder": owner,
        "epoch": new_epoch,
        "acquired_at": record["acquired_at"],
        "expires_at": record["expires_at"],
        "heartbeat": record["heartbeat"],
        "ttl": record["ttl"],
        "needs_confirmation": bool(plan["needs_confirmation"]),
        "inflight_tools": list(plan["inflight_tools"]),
        "snapshot_checked": snapshot is not None,
        "previous_owner": str(previous.get("owner") or "") if takeover else "",
        "previous_epoch": _int_of(previous.get("epoch"), 0) if takeover else 0,
        "plan_detail": plan.get("detail") or {},
        "plan_why": plan.get("why") or "",
    }
    if not takeover:
        return _ok("acquired", "free", "lease.acquired", fields=fields,
                   args={"session": session_id, "epoch": new_epoch,
                         "expires": _fmt_ts(record["expires_at"])})
    if plan["needs_confirmation"]:
        return _ok(
            "taken_over", "expired", "lease.taken_over.needs_confirmation",
            fields=fields,
            args={"session": session_id, "epoch": new_epoch,
                  "previous": fields["previous_owner"] or "-",
                  "count": len(plan["inflight_tools"]),
                  "tools": ", ".join(plan["inflight_tools"]) or "-",
                  "why": plan["why"] or "-"})
    return _ok("taken_over", "expired", "lease.taken_over", fields=fields,
               args={"session": session_id, "epoch": new_epoch,
                     "previous": fields["previous_owner"] or "-"})


def acquire(session_id: str, owner: str, *, root: str = "", path: str = "",
            ttl: float = DEFAULT_TTL, snapshot=None, now=None, mono=None,
            host=None, tolerance: float = CLOCK_TOLERANCE,
            lock_timeout: float = LOCK_TIMEOUT) -> "LeaseHandle":
    """获取或接管租约；返回 :class:`LeaseHandle`（``.result`` 是纯 JSON 字典）。"""
    sid = str(session_id or "")
    who = str(owner or "")
    if not sid or not who:
        res = _fail("denied", "bad_args", "lease.error.bad_args",
                    detail="session_id 与 owner 都不能为空",
                    fail_closed=True)
        res.update({"session_id": sid, "owner": who, "path": ""})
        return LeaseHandle(res)
    try:
        ttl_v = float(ttl)
    except (TypeError, ValueError):
        ttl_v = 0.0
    if ttl_v < MIN_TTL or not math.isfinite(ttl_v):
        res = _fail("denied", "bad_args", "lease.error.bad_args",
                    detail="ttl 必须是 >= %.1fs 的有限值，收到 %r"
                           % (MIN_TTL, ttl),
                    fail_closed=True)
        res.update({"session_id": sid, "owner": who, "path": ""})
        return LeaseHandle(res)
    clock = _clock(now, mono, host)
    if not (math.isfinite(clock["now"]) and math.isfinite(clock["mono"])):
        res = _fail("denied", "clock", "lease.error.clock",
                    detail="墙钟或单调量不是有限值", fail_closed=True,
                    args={"why": "非有限值"})
        res.update({"session_id": sid, "owner": who, "path": ""})
        return LeaseHandle(res)
    try:
        target = os.path.abspath(path or lease_path(sid, root=root))
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    except OSError as e:
        res = _fail("denied", "io_error", "lease.error.write",
                    detail="无法准备租约目录：%s: %s" % (type(e).__name__, e),
                    fail_closed=True, args={"why": str(e)})
        res.update({"session_id": sid, "owner": who, "path": ""})
        return LeaseHandle(res)
    try:
        with _FileLock(target + ".guard", timeout=lock_timeout):
            res = _acquire_locked(target, sid, who, ttl_v, snapshot, clock,
                                  float(tolerance))
    except _LockBusy as e:
        res = _fail("denied", "busy", "lease.error.busy",
                    detail=str(e), fail_closed=True, args={"why": str(e)})
    except OSError as e:
        res = _fail("denied", "io_error", "lease.error.write",
                    detail="租约路径不可用：%s: %s" % (type(e).__name__, e),
                    fail_closed=True, args={"why": str(e)})
    res.update({"session_id": sid, "owner": who, "path": target})
    return LeaseHandle(res)


# ------------------------------------------------------------------ 续约/释放
def renew(path: str, session_id: str, owner: str, epoch: int, *,
          ttl: float = DEFAULT_TTL, now=None, mono=None, host=None,
          tolerance: float = CLOCK_TOLERANCE,
          lock_timeout: float = LOCK_TIMEOUT) -> dict:
    """续约；任何失败都返回 ``status="lost"``，调用方必须立即停止写入。"""
    clock = _clock(now, mono, host)
    try:
        with _FileLock(os.path.abspath(str(path)) + ".guard",
                       timeout=lock_timeout):
            return _renew_locked(path, session_id, owner, epoch, ttl, clock,
                                 float(tolerance))
    except _LockBusy as e:
        return _fail("lost", "busy", "lease.error.lost", detail=str(e),
                     fail_closed=True, args={"why": str(e)})
    except OSError as e:
        return _fail("lost", "io_error", "lease.error.lost",
                     detail="续约失败：%s: %s" % (type(e).__name__, e),
                     fail_closed=True, args={"why": str(e)})


def _renew_locked(path: str, session_id: str, owner: str, epoch: int,
                  ttl: float, clock: dict, tolerance: float) -> dict:
    info = inspect(path, now=clock["now"], mono=clock["mono"],
                   host=clock["host"], tolerance=tolerance)
    if info["state"] == "free":
        return _fail("lost", "missing", "lease.error.lost",
                     detail="租约文件不存在", fail_closed=True,
                     args={"why": "missing"})
    if info["state"] == "anomaly":
        return _fail("lost", "corrupt", "lease.error.lost",
                     detail=info["detail"], fail_closed=True,
                     args={"why": info["detail"] or info["reason"]})
    if _int_of(info.get("epoch"), 0) != _int_of(epoch, 0):
        return _fail("lost", "fenced", "lease.error.fenced",
                     detail="own_epoch=%r disk_epoch=%r"
                            % (epoch, info.get("epoch")),
                     fields={"holder": info.get("holder"),
                             "epoch": info.get("epoch")},
                     args={"own": _int_of(epoch, 0),
                           "disk": _int_of(info.get("epoch"), 0)})
    if str(info.get("holder") or "") != str(owner or ""):
        return _fail("lost", "not_owner", "lease.error.not_owner",
                     detail="owner=%s holder=%s" % (owner, info.get("holder")),
                     fields={"holder": info.get("holder"),
                             "expires_at": info.get("expires_at")},
                     args={"holder": info.get("holder") or "-"})
    if info["state"] != "held":
        return _fail("lost", "expired", "lease.error.expired",
                     detail=info["detail"], fields={"epoch": info.get("epoch")},
                     args={"epoch": info.get("epoch")})
    rec = dict(info["record"] or {})
    rec.update({
        "expires_at": round(clock["now"] + float(ttl), 3),
        "heartbeat": round(clock["now"], 3),
        "ttl": round(float(ttl), 3),
        "host": clock["host"],
        "mono": round(clock["mono"], 6),
        "pid": os.getpid(),
    })
    ok, why = _write_record(path, rec)
    if not ok:
        return _fail("lost", "write_failed", "lease.error.lost",
                     detail="续约写盘失败：%s" % (why or "未知错误"),
                     fail_closed=True,
                     fields={"epoch": rec.get("epoch")},
                     args={"why": why or "未知错误"})
    return _ok("renewed", "held", "lease.renewed",
               fields={"session_id": session_id, "owner": owner,
                       "epoch": rec.get("epoch"),
                       "expires_at": rec["expires_at"],
                       "heartbeat": rec["heartbeat"]},
               args={"expires": _fmt_ts(rec["expires_at"])})


def release(path: str, session_id: str, owner: str, epoch: int, *,
            now=None, mono=None, host=None,
            tolerance: float = CLOCK_TOLERANCE,
            lock_timeout: float = LOCK_TIMEOUT) -> dict:
    """释放租约；非持有者 / epoch 不匹配时拒绝。"""
    clock = _clock(now, mono, host)
    try:
        with _FileLock(os.path.abspath(str(path)) + ".guard",
                       timeout=lock_timeout):
            info = inspect(path, now=clock["now"], mono=clock["mono"],
                           host=clock["host"], tolerance=tolerance)
            if info["state"] == "free":
                return _ok("released", "already_free", "lease.released",
                           fields={"session_id": session_id, "owner": owner,
                                   "epoch": 0})
            if info["state"] == "anomaly":
                return _fail("denied", "corrupt", "lease.error.corrupt",
                             detail=info["detail"], fail_closed=True,
                             args={"why": info["detail"]})
            if str(info.get("holder") or "") != str(owner or ""):
                return _fail("denied", "not_owner", "lease.error.not_owner",
                             detail="owner=%s holder=%s"
                                    % (owner, info.get("holder")),
                             args={"holder": info.get("holder") or "-"})
            if _int_of(info.get("epoch"), 0) != _int_of(epoch, 0):
                return _fail("denied", "fenced", "lease.error.fenced",
                             fields={"epoch": info.get("epoch")},
                             args={"own": _int_of(epoch, 0),
                                   "disk": _int_of(info.get("epoch"), 0)})
            try:
                os.remove(os.path.abspath(str(path)))
            except OSError as e:
                return _fail("denied", "io_error", "lease.error.write",
                             detail="删除租约失败：%s: %s"
                                    % (type(e).__name__, e),
                             fail_closed=True, args={"why": str(e)})
            return _ok("released", "released", "lease.released",
                       fields={"session_id": session_id, "owner": owner,
                               "epoch": _int_of(epoch, 0),
                               "expires_at": info.get("expires_at")})
    except _LockBusy as e:
        return _fail("denied", "busy", "lease.error.busy", detail=str(e),
                     fail_closed=True, args={"why": str(e)})
    except OSError as e:
        return _fail("denied", "io_error", "lease.error.write",
                     detail="释放失败：%s: %s" % (type(e).__name__, e),
                     fail_closed=True, args={"why": str(e)})


# ------------------------------------------------------------------ 持有句柄
class LeaseHandle:
    """调用方手里的持有凭证：失败后**本地**立即降级，绝不静默续写。"""

    def __init__(self, result):
        self.result = dict(result or {})
        self._lost = False

    @property
    def ok(self) -> bool:
        return bool(self.result.get("ok"))

    @property
    def lost(self) -> bool:
        return bool(self._lost or self.result.get("status") in
                    ("lost", "denied", "error"))

    @property
    def session_id(self) -> str:
        return str(self.result.get("session_id") or "")

    @property
    def owner(self) -> str:
        return str(self.result.get("owner") or "")

    @property
    def epoch(self) -> int:
        return _int_of(self.result.get("epoch"), 0)

    @property
    def path(self) -> str:
        return str(self.result.get("path") or "")

    def _local_lost(self, why: str) -> dict:
        self._lost = True
        out = _fail("lost", "local_lost", "lease.error.lost",
                    detail=why, fail_closed=True, args={"why": why})
        self.result.update({k: out.get(k) for k in
                            ("ok", "status", "reason", "message_key",
                             "message", "detail")})
        return out

    def renew(self, **kw) -> dict:
        if not self.ok or not self.path or self.epoch <= 0:
            return self._local_lost("句柄未持有租约，不能续约")
        out = renew(self.path, self.session_id, self.owner, self.epoch, **kw)
        self.result.update({k: out.get(k) for k in
                            ("ok", "status", "reason", "message_key",
                             "message", "detail", "epoch", "expires_at")})
        if out.get("status") != "renewed":
            self._lost = True
        return out

    def release(self) -> dict:
        if not self.path or self.epoch <= 0:
            return self._local_lost("句柄未持有租约，不能释放")
        out = release(self.path, self.session_id, self.owner, self.epoch)
        if out.get("ok"):
            self.result.update({"ok": False, "status": "released"})
            self._lost = True
        return out

    def assert_writable(self, **kw) -> dict:
        """写前闸门；本地已降级时**不再**读盘找理由，直接拒绝。"""
        if self._lost:
            return _fail("denied", "local_lost", "lease.error.lost",
                         detail="本进程已判定失去租约", fail_closed=True,
                         args={"why": "local_lost"})
        if not self.ok or not self.path or self.epoch <= 0:
            return _fail("denied", "not_holder", "lease.error.not_owner",
                         detail="句柄未持有租约",
                         args={"holder": self.result.get("holder") or "-"})
        out = check_write(self.path, self.session_id, self.owner, self.epoch,
                          **kw)
        if not out.get("ok"):
            self._lost = True
        return out

    def to_dict(self) -> dict:
        return dict(self.result)
