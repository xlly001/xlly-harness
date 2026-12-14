"""子 Agent 运行表 + 信箱：`$XLLY_DATA/subagents/<id>.json`。

契约见 `docs/ai/TEAM.md` §3。一个子 Agent 一份文件（**不是**一个大 JSON），
理由：写者是**多个线程**（每个后台 spawn 一个），一份文件一个大锁意味着
「A 完成落盘」会把「B 正在追加的信箱」整份覆盖 —— 与 `storage/tasks.py`
顶上那段实跑事故（并发 task_add 互相覆盖）是同一个坑，这里从数据结构上避开。

设计要点：
- 数据根只认 `config.ROOT_DIR`（便携版 `<根>/data`，测试用 `XLLY_DATA` 隔离），
  在本模块里**每次都现读**，不缓存 —— 测试改根、热切换都立刻生效；
- 写：临时文件 + flush + fsync + os.replace（同 `storage/tasks.py:88` 口径），
  进程内 `threading.RLock`（同口径）；不同 id 的写入不互相阻塞；
- 读：文件缺失 = 没这个 Agent（`{"error": ...}`），**不抛**；坏文件改名
  `*.corrupt-<时间>` 留档再回错，不静默清空（同 `storage/tasks.py:71`）；
- `list_agents(host=False)`：跨进程只读视角。给**别的进程**（TUI 侧栏、`/team`
  只读面板）看运行表用，只读文件、绝不写；不传 `host` 的连接同进程，才走活表。
- 所有对外 API 只返回 dict，出错返回 `{"error": "..."}`，**绝不抛**。

数据结构（单文件）：
{
  "version": 1,
  "id": "sa-1a2b3c4d",
  "name": "researcher", "role": "researcher", "task": "...",
  "task_id": "task-3",
  "state": "running",            # running / done / failed / cancelled
  "output": "", "error": "",
  "pid": 1234, "thread": "Thread-3",
  "inbox": [{"id": "m1", "from": "lead", "text": "...", "ts": "...", "read": false}],
  "started_ts": "2026-10-22 21:41:00", "updated_ts": "2026-10-22 21:41:00",
  "lease_ts": "2026-10-22 21:41:30",   # [2026-11-03 P2a] 最近一次心跳
  "lease_ttl": 120                     # 租约秒数（0/缺省 = 用全局默认）
}
"""
import json
import os
import tempfile
import threading
import uuid
from datetime import datetime

from .. import config
from ..quiet import note as _qnote

VERSION = 1
STATES = ("running", "done", "failed", "cancelled")
TERMINAL = ("done", "failed", "cancelled")     # 终态：wait 只认这几个

# 进程内串行化「读 - 改 - 写」。粒度按 id 分锁 + 全局兜底：
#   register/finish/send 都只碰自己那一份文件，按 id 分锁即可并发；
#   目录级操作（建目录）与跨 id 的 list 走全局锁。
_LOCK = threading.RLock()
_ID_LOCKS = {}
_ID_LOCKS_LOCK = threading.RLock()

MAX_TEXT = 64 * 1024          # 单条信箱正文上限（与 agents_lang 正文上限同口径）

#: [2026-11-03 P2a] 子 Agent 租约默认秒数：心跳超过这个时长没更新，且线程/进程
#: 也证明不了它还活着，就判为「父进程已退出 / 线程已死」，回收成 failed。
#: 可用 config.SUBAGENT_LEASE_TTL 或 XLLY_SUBAGENT_LEASE_TTL 覆盖。
DEFAULT_LEASE_TTL = 120.0


# ── 路径与时间 ────────────────────────────────────────────────────────────


def _root():
    """数据根：**每次现读** config.ROOT_DIR（测试改根立刻生效，不缓存）。"""
    return str(config.ROOT_DIR)


def _dir():
    return os.path.join(_root(), "subagents")


def path(sid):
    """某个 Agent 的落盘路径（调用方负责先确认 sid 合法；非法返回 ""）。"""
    ok, _ = _valid_id(sid)
    if not ok:
        return ""
    return os.path.join(_dir(), ok + ".json")


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ── 租约（P2a）：心跳 / 过期 / 进程存活 ──────────────────────────────────

def _lease_ttl(rec=None):
    """租约秒数：记录自带优先，其次 config / 环境变量，最后默认 120s。"""
    try:
        if isinstance(rec, dict):
            v = float(rec.get("lease_ttl") or 0)
            if v > 0:
                return v
    except (TypeError, ValueError):
        # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
        pass
    try:
        env = os.environ.get("XLLY_SUBAGENT_LEASE_TTL")
        if env is not None and str(env).strip() != "":
            return max(1.0, float(env))
    except (TypeError, ValueError):
        # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
        pass
    try:
        v = float(getattr(config, "SUBAGENT_LEASE_TTL", 0) or 0)
        if v > 0:
            return v
    except (TypeError, ValueError):
        # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
        pass
    return DEFAULT_LEASE_TTL


def _age_seconds(ts):
    """ISO 文本时间戳到现在的秒数；解析不了返回 None（不拿它做生死判断）。"""
    s = str(ts or "").strip()
    if not s:
        return None
    try:
        return max(0.0, (datetime.now() - datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
                         ).total_seconds())
    except Exception:                                            # noqa: BLE001
        # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
        return None


def _pid_alive(pid):
    """进程是否还活着。探测失败一律按「活」处理（宁可漏收，不误杀）。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
        return False
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not h:
                return False
            try:
                code = wintypes.DWORD()
                ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
                return bool(ok) and code.value == STILL_ACTIVE
            finally:
                k32.CloseHandle(h)
        except Exception:                                        # noqa: BLE001
            return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
        return False
    except PermissionError:
        return True
    except Exception:                                            # noqa: BLE001
        return True


def _thread_alive(name):
    """本进程内是否还有同名线程（拿不到就当活，避免误杀）。"""
    if not name:
        return True
    try:
        return any(t.name == str(name) for t in threading.enumerate())
    except Exception:                                            # noqa: BLE001
        return True


def heartbeat(sid, ttl=None):
    """心跳：刷新租约。返回 `{"agent": {...}}`。

    后台 runner 每隔租约的 1/3 调一次；跨进程重启后，reap_stale 就靠它判断
    「这个 running 是真的在跑，还是父进程已经没了」。
    """
    ok, msg = _valid_id(sid)
    if not ok:
        return _err(msg)
    try:
        with _id_lock(ok):
            rec, e = _read_json(path(ok))
            if rec is None:
                return _err(e)
            if rec["state"] != "running":
                return _err("agent 已收尾（state=%s），不再续租" % rec["state"],
                            agent=_public(rec))
            now = _now()
            rec["lease_ts"] = now
            rec["updated_ts"] = now
            if ttl:
                try:
                    rec["lease_ttl"] = float(ttl)
                except (TypeError, ValueError):
                    # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
                    pass
            _write_json(path(ok), rec)
            return {"agent": _public(rec)}
    except Exception as _e:                                        # noqa: BLE001
        _qnote(_e, "storage/subagent_registry:heartbeat")
        return _err("续租失败：%s" % _e)


def stale_reason(rec):
    """该 running 记录已不可信的原因；返回 "" 表示「还活着 / 不是 running」。

    判定顺序（强信号优先）：
      1) pid 已退出 → 父进程没了；
      2) 同进程但记录里的线程名已不存在 → 线程死了但没写终态；
      3) 租约超过 TTL 没心跳 → 跨进程时唯一可用的判据。
    """
    if not isinstance(rec, dict) or str(rec.get("state")) != "running":
        return ""
    pid = rec.get("pid") or 0
    if pid and not _pid_alive(pid):
        return "父进程已退出（pid=%s）" % pid
    if pid and int(pid) == os.getpid() and not _thread_alive(rec.get("thread")):
        return "线程已结束但未收尾（thread=%s）" % (rec.get("thread") or "?")
    age = _age_seconds(rec.get("lease_ts") or rec.get("updated_ts"))
    ttl = _lease_ttl(rec)
    if age is not None and age > ttl:
        return "租约过期（%.0fs 无心跳，ttl=%.0fs）" % (age, ttl)
    return ""


def reap_stale(ttl=None, dry_run=False, recs=None):
    """回收失联的子 Agent：把 stale 的 running 记录写成 failed。

    返回 `{"checked", "reaped": [...], "skipped"}`。`dry_run=True` 只报告不写。
    `recs` 传入已扫描的记录可避免二次扫盘（list_agents 用）；回收时**原地更新**
    传入记录的 state/error，调用方后续排序过滤直接看到新状态。
    这是 Super-agent「Watchdog」里最小的一块：先做**规则判定**，不做模型判定。
    """
    if recs is None:
        recs, skipped = _scan(host=True)
    else:
        skipped = 0
    reaped = []
    for rec in recs:
        if str(rec.get("state")) != "running":
            continue
        why = stale_reason(rec)
        if not why:
            continue
        if ttl is not None:
            age = _age_seconds(rec.get("lease_ts") or rec.get("updated_ts"))
            if age is not None and age <= float(ttl):
                continue
        if not dry_run:
            try:
                with _id_lock(rec["id"]):
                    fresh, _e = _read_json(path(rec["id"]))
                    if fresh is None or fresh.get("state") != "running":
                        continue
                    fresh["state"] = "failed"
                    fresh["error"] = (fresh.get("error") or "") or ("租约回收：" + why)
                    fresh["updated_ts"] = _now()
                    _write_json(path(rec["id"]), fresh)
                    rec.update({"state": "failed", "error": fresh["error"],
                                "updated_ts": fresh["updated_ts"]})
            except Exception as _e:                               # noqa: BLE001
                _qnote(_e, "storage/subagent_registry:reap_stale")
                continue
        reaped.append({"id": rec["id"], "reason": why})
    return {"checked": len(recs), "reaped": reaped, "skipped": skipped}


def _id_lock(sid):
    with _ID_LOCKS_LOCK:
        lk = _ID_LOCKS.get(sid)
        if lk is None:
            lk = _ID_LOCKS[sid] = threading.RLock()
        return lk


def _valid_id(sid):
    """校验并归一化 id。返回 (id, None) 或 (None, 错误文本)。

    只认本模块生成的 `sa-<hex8>`：id 会拼进文件名，放开就等于让调用方
    传 `../../tasks` 这样的路径穿越（Windows 上还有 `:` 与保留名）。
    """
    if not isinstance(sid, str):
        return None, "agent id 必须是字符串，收到 %s" % type(sid).__name__
    s = sid.strip()
    if not s:
        return None, "agent id 不能为空"
    if len(s) > 64:
        return None, "agent id 过长（%d > 64）" % len(s)
    if not s.startswith("sa-") or len(s) <= 3:
        return None, "agent id 形状不对：%r（应形如 sa-1a2b3c4d）" % s
    tail = s[3:]
    if not all(c in "0123456789abcdef" for c in tail.lower()):
        return None, "agent id 只能含十六进制：%r" % s
    for bad in ("/", "\\", ":", ".."):
        if bad in s:
            return None, "agent id 含非法字符 %r：%r" % (bad, s)
    return s, None


# ── 原子读写 ──────────────────────────────────────────────────────────────


def _write_json(p, data):
    """原子写：同目录临时文件 -> flush -> fsync -> os.replace（同 tasks.py 口径）。"""
    d = os.path.dirname(p)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e_fsync:                        # noqa: BLE001
                _qnote(_e_fsync, "storage/subagent_registry:_write:fsync")
        os.replace(tmp, p)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass  # 有意 best-effort：临时文件清理尽力而为；主异常照常 raise
        raise


def _quarantine(p, why):
    """把坏文件改名 `*.corrupt-<时刻>` 留档（不静默丢弃）。留档失败也不抛。"""
    try:
        bad = "%s.corrupt-%s" % (p, datetime.now().strftime("%Y%m%d-%H%M%S"))
        os.replace(p, bad)
        _qnote(RuntimeError("子 agent 记录不可用，已留档到 %s：%s" % (bad, why)),
               "storage/subagent_registry:read-corrupt")
        return bad
    except Exception:                                            # noqa: BLE001
        # 有意 best-effort：留档失败返回空串（有 _qnote 审计过的坏文件），
        # 不让"留档动作本身"干扰主流程 —— 但绝不假装数据正常。
        return ""


def _read_json(p):
    """读一份记录。返回 (data, None) 或 (None, 错误文本)。

    坏文件（解析失败 / 不是对象）一律改名 `*.corrupt-<时刻>` 留档后回错 ——
    不静默清空、也不让上层崩。**两种坏法都要留档**：只留解析失败的，形状不对的
    （比如顶层是数组）会原地留着，下一次 `_write_json` 就把用户数据覆盖没了。
    """
    if not os.path.exists(p):
        return None, "没有这个 agent：%s" % os.path.basename(p)[:-5]
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as _e:                                      # noqa: BLE001
        _quarantine(p, _e)
        return None, "子 agent 记录损坏（已留档）：%s" % os.path.basename(p)
    if not isinstance(data, dict):
        _quarantine(p, "顶层不是对象而是 %s" % type(data).__name__)
        return None, "子 agent 记录不是对象（已留档）：%s" % os.path.basename(p)
    _normalize(data, os.path.basename(p)[:-5])
    return data, None


def _normalize(rec, fallback_id=""):
    """把一份记录补成契约形状（老版本/手改/半截文件的容错，不抛）。"""
    rid = str(rec.get("id") or fallback_id or "")
    rec["id"] = rid
    rec["version"] = int(rec.get("version") or VERSION)
    # 缺省名取 id 的**后 4 个字符**（不能按字节切：`sa-` + 4 位十六进制时
    # `hex[:4]` 会是 "sa-1"，名字变成 agent-sa-1 —— 契约写的是 name 缺省 `agent-<id后4位>`
    tail = rid[-4:] if rid else ""
    rec["name"] = str(rec.get("name") or ("agent-" + tail))
    rec["role"] = str(rec.get("role") or "")
    rec["task"] = str(rec.get("task") or "")
    rec["task_id"] = str(rec.get("task_id") or "")
    st = str(rec.get("state") or "running")
    rec["state"] = st if st in STATES else "running"
    rec["output"] = rec.get("output") if isinstance(rec.get("output"), str) else str(rec.get("output") or "")
    rec["error"] = rec.get("error") if isinstance(rec.get("error"), str) else str(rec.get("error") or "")
    # pid/thread 只做诊断：坏值回 0/""，不让它把整个记录搞崩
    try:
        rec["pid"] = int(rec.get("pid") or 0)
    except Exception:                                            # noqa: BLE001
        rec["pid"] = 0
    rec["thread"] = str(rec.get("thread") or "")
    inbox = rec.get("inbox")
    if not isinstance(inbox, list):
        inbox = []
    clean = []
    for it in inbox:
        if not isinstance(it, dict):
            continue
        clean.append({"id": str(it.get("id") or ""),
                      "from": str(it.get("from") or ""),
                      "text": str(it.get("text") or ""),
                      "ts": str(it.get("ts") or ""),
                      "read": bool(it.get("read", False))})
    rec["inbox"] = clean
    rec["started_ts"] = str(rec.get("started_ts") or "")
    rec["updated_ts"] = str(rec.get("updated_ts") or rec["started_ts"])
    # [2026-11-03 P2a] 租约字段：老记录缺省按「最后更新时间」起租，
    # 这样升级前的 running 记录也能被正确回收，不会永远挂着。
    rec["lease_ts"] = str(rec.get("lease_ts") or rec["updated_ts"]
                           or rec["started_ts"])
    try:
        rec["lease_ttl"] = float(rec.get("lease_ttl") or 0)
    except (TypeError, ValueError):
        rec["lease_ttl"] = 0.0
    return rec


def _public(rec):
    """对外返回的副本：调用方改返回值不能污染落盘数据。"""
    out = dict(rec)
    out["inbox"] = [dict(m) for m in rec.get("inbox") or []]
    return out


def _err(msg, **extra):
    d = {"error": str(msg)}
    d.update(extra)
    return d


# ── 注册 ──────────────────────────────────────────────────────────────────


def _new_id_unlocked():
    """`sa-<hex8>`，全目录唯一（碰撞重掷，绝不覆盖已有记录）。

    必须是「检查存在 + 准备写入」都在 `_LOCK` 里完成 —— 两个线程同时
    `uuid4` 撞同一个 id 的概率极低，但**真的撞上**时后写的会把先写的
    整份记录覆盖（同一个坑：`os.path.exists` 单独拿出来判就是 TOCTOU）。
    调用方（`register`）已在 `_LOCK` 内，故这里不再加锁。
    """
    for _ in range(64):
        sid = "sa-" + uuid.uuid4().hex[:8]
        if not os.path.exists(os.path.join(_dir(), sid + ".json")):
            return sid
    # 退到更长的 id，保证「绝不覆盖」这条优先于「格式好看」
    return "sa-" + uuid.uuid4().hex[:16]


def register(name, role="", task="", task_id="", thread=""):
    """登记一个新子 Agent（state=running）。返回 `{"agent": {...}}`。

    `name` 空则缺省 `agent-<id后4位>`；线程名缺省取当前线程名（诊断用）。
    """
    try:
        nm = str(name or "").strip()
        if thread is None or thread == "":
            thread = threading.current_thread().name
        with _LOCK:
            try:
                os.makedirs(_dir(), exist_ok=True)
            except Exception as _e:                              # noqa: BLE001
                return _err("建 subagents 目录失败：%s" % _e)
            sid = _new_id_unlocked()
            now = _now()
            rec = _normalize({
                "version": VERSION,
                "id": sid,
                "name": nm,
                "role": str(role or ""),
                "task": str(task or ""),
                "task_id": str(task_id or ""),
                "state": "running",
                "output": "",
                "error": "",
                "pid": os.getpid(),
                "thread": str(thread or ""),
                "inbox": [],
                "started_ts": now,
                "updated_ts": now,
            }, sid)
            p = os.path.join(_dir(), sid + ".json")
            # 文件名用 "x" 模式落盘本可挡碰撞，但 `_write_json` 走的是
            # mkstemp + os.replace（要覆盖语义），所以唯一性在选 id 时保证。
            _write_json(p, rec)
        return {"agent": _public(rec)}
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "storage/subagent_registry:register")
        return _err("登记子 agent 失败：%s" % _e)


# ── 查询 ──────────────────────────────────────────────────────────────────


def _scan(host=True):
    """扫目录读出全部记录。返回 (记录列表, 跳过的坏文件数)。"""
    d = _dir()
    try:
        names = sorted(os.listdir(d))
    except FileNotFoundError:
        # 有意 best-effort：目录还没建 = 确实没有记录，返回空清单是事实
        return [], 0
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "storage/subagent_registry:_scan")
        return [], 0
    out = []
    skipped = 0
    for fn in names:
        if not fn.endswith(".json"):
            continue
        sid = fn[:-5]
        if not _valid_id(sid)[0]:
            continue
        rec, e = _read_json(os.path.join(d, fn))
        if rec is None:
            # 坏文件已被 `_read_json` 改名留档 —— 那是「真的坏了」，必须计数；
            # 若原文件还在（读失败但没留档成功），也算坏；只有文件彻底不见
            # （扫描期间被别的进程删掉）才是正常竞争，不计数。
            still = os.path.exists(os.path.join(d, fn))
            quarantined = [x for x in os.listdir(d)
                           if x.startswith(fn + ".corrupt-")]
            if still or quarantined:
                skipped += 1
            continue
        out.append(rec)
    return out, skipped


def get(sid):
    """读一个子 Agent。返回 `{"agent": {...}}`；没有/坏文件返回 `{"error": ...}`。"""
    ok, msg = _valid_id(sid)
    if not ok:
        return _err(msg)
    try:
        with _id_lock(ok):
            rec, e = _read_json(path(ok))
        if rec is None:
            return _err(e)
        return {"agent": _public(rec)}
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "storage/subagent_registry:get")
        return _err("读子 agent 失败：%s" % _e)


def list_agents(state=None, host=True):
    """运行表。返回 `{"agents": [...], "count": n}`。

    排序：running 优先、再按启动时间倒序（新的在上），同刻按 id。
    `state` 可以是单值或列表；非法 state 如实报错（不静默回全表 ——
    静默回全表会让「只看失败的」悄悄看到全部，是最难查的那种错）。
    """
    try:
        if state is None or state == "":
            want = None
        elif isinstance(state, (list, tuple, set)):
            want = [str(s).strip() for s in state if str(s).strip()]
        else:
            want = [str(state).strip()]
        if want is not None:
            bad = [s for s in want if s not in STATES]
            if bad:
                return _err("未知 state：%s（可用：%s）"
                            % (", ".join(bad), ", ".join(STATES)))
            if not want:
                return _err("state 给定了但为空；要全表请传 None")
        recs, skipped = _scan(host=host)
        if host:
            # [2026-11-03 P2a] 同进程视角：先把失联的 running 收成 failed 再列，
            # 避免「父进程已死、子任务永远 running」这种假状态被界面当真。
            try:
                reap_stale(recs=recs)
            except Exception as _e:                              # noqa: BLE001
                _qnote(_e, "storage/subagent_registry:list-reap")
        if want is not None:
            recs = [r for r in recs if r["state"] in want]
        order = {s: i for i, s in enumerate(STATES)}
        recs.sort(key=lambda r: (order.get(r["state"], 9),
                                 _neg_ts(r.get("started_ts")), r["id"]))
        out = [_public(r) for r in recs]
        res = {"agents": out, "count": len(out)}
        if skipped:
            res["skipped"] = skipped          # 坏文件跳过数：如实报，不假装干净
        return res
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "storage/subagent_registry:list_agents")
        return _err("列子 agent 失败：%s" % _e)


def _neg_ts(ts):
    """时间戳倒序用的排序键（字符串时间戳 -> 取反的整数，坏值排最后）。"""
    s = str(ts or "").replace("-", "").replace(":", "").replace(" ", "")
    try:
        n = int(s)
    except Exception:                                            # noqa: BLE001
        return -10 ** 30
    return -n


# ── 信箱 ──────────────────────────────────────────────────────────────────


def send(sid, text, sender="lead"):
    """往该子 Agent 信箱追加一条。返回 `{"message": {...}, "agent": {...}}`。

    空正文拒绝（一句空话写进信箱等于噪声，而且会让「插话成功」变假）；正文超过
    MAX_TEXT 截断并标注，不整条丢。记账式写入：进程内追加 + 立即落盘。
    """
    ok, msg = _valid_id(sid)
    if not ok:
        return _err(msg)
    body = str(text if text is not None else "")
    if not body.strip():
        return _err("消息正文不能为空")
    if len(body) > MAX_TEXT:
        body = body[:MAX_TEXT] + "…（已截断，原长 %d）" % len(body)
    who = str(sender or "").strip() or "lead"
    try:
        with _id_lock(ok):
            rec, e = _read_json(path(ok))
            if rec is None:
                return _err(e)
            inbox = rec["inbox"]
            n = 0
            for m in inbox:
                mid = m.get("id", "")
                if mid.startswith("m") and mid[1:].isdigit():
                    n = max(n, int(mid[1:]))
            item = {"id": "m%d" % (n + 1), "from": who, "text": body,
                    "ts": _now(), "read": False}
            inbox.append(item)
            rec["updated_ts"] = item["ts"]
            _write_json(path(ok), rec)
            return {"message": dict(item), "agent": _public(rec)}
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "storage/subagent_registry:send")
        return _err("写入信箱失败：%s" % _e)


def inbox(sid, unread_only=True):
    """读信箱。返回 `{"messages": [...], "count": n, "unread": n}`。

    **纯读**：不置已读（置已读是 `mark_read` 的事）—— 读一次就自动吃掉未读，
    会让「并排看一眼 / 真消费」混在一起，插话被看了却没被响应还查不出来。
    """
    ok, msg = _valid_id(sid)
    if not ok:
        return _err(msg)
    try:
        with _id_lock(ok):
            rec, e = _read_json(path(ok))
        if rec is None:
            return _err(e)
        msgs = [dict(m) for m in rec["inbox"]]
        unread = sum(1 for m in msgs if not m.get("read"))
        if unread_only:
            msgs = [m for m in msgs if not m.get("read")]
        return {"messages": msgs, "count": len(msgs), "unread": unread}
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "storage/subagent_registry:inbox")
        return _err("读信箱失败：%s" % _e)


def mark_read(sid, ids=None):
    """把信箱消息置已读（`ids=None` = 全部）。返回 `{"agent": {...}, "read": n}`。"""
    ok, msg = _valid_id(sid)
    if not ok:
        return _err(msg)
    if ids is not None and not isinstance(ids, (list, tuple, set)):
        return _err("ids 必须是列表（None 表示全部）")
    want = None
    if ids is not None:
        want = set(str(i).strip() for i in ids)
        if not want:
            return _err("ids 给定了但为空；要全部置已读请传 None")
    try:
        with _id_lock(ok):
            rec, e = _read_json(path(ok))
            if rec is None:
                return _err(e)
            n = 0
            for m in rec["inbox"]:
                if m.get("read"):
                    continue
                if want is not None and m.get("id") not in want:
                    continue
                m["read"] = True
                n += 1
            missing = []
            if want is not None:
                have = set(m.get("id") for m in rec["inbox"])
                missing = sorted(want - have)
            if n:
                rec["updated_ts"] = _now()
                _write_json(path(ok), rec)
            res = {"agent": _public(rec), "read": n}
            if missing:
                res["missing"] = missing      # 没找到的消息如实报，不当成已读
            return res
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "storage/subagent_registry:mark_read")
        return _err("置已读失败：%s" % _e)


# ── 终态 ──────────────────────────────────────────────────────────────────


def finish(sid, state, output="", error=""):
    """收尾：把 state 置为 done/failed/cancelled。

    只许 running -> 终态（**重复 finish 不覆盖**：先到的那次才是真相，
    后到的自带 error 把成功改成失败是「假失败」的同源坑）。要重试请重新 register。
    """
    ok, msg = _valid_id(sid)
    if not ok:
        return _err(msg)
    st = str(state or "").strip().lower()
    if st not in TERMINAL:
        return _err("finish 的 state 只能是 %s，收到 %r" % ("/".join(TERMINAL), state))
    try:
        with _id_lock(ok):
            rec, e = _read_json(path(ok))
            if rec is None:
                return _err(e)
            if rec["state"] != "running":
                return _err("agent 已收尾（state=%s），重复 finish 被拒绝：%s"
                            % (rec["state"], ok), agent=_public(rec))
            rec["state"] = st
            if output:
                rec["output"] = str(output)
            if error:
                rec["error"] = str(error)
            if st == "failed" and not rec["error"]:
                rec["error"] = "未提供失败原因"
            rec["updated_ts"] = _now()
            _write_json(path(ok), rec)
            return {"agent": _public(rec)}
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "storage/subagent_registry:finish")
        return _err("收尾失败：%s" % _e)


# ── 诊断辅助（给 agent_wait / CLI 用，纯读） ──────────────────────────────


def is_terminal(rec):
    """一份记录是否已到终态（给 `agent_wait` 判断「还在跑」用）。"""
    return isinstance(rec, dict) and str(rec.get("state") or "") in TERMINAL


def unread_count(sid):
    """未读数（纯读，给等待循环判断要不要提示「有新插话」）。出错回 0。"""
    r = inbox(sid, unread_only=True)
    return int(r.get("unread") or 0) if "error" not in r else 0
