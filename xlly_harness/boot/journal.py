"""回合日志（turn journal）：把「正在跑的这轮任务」落盘。

背景
----
xlly 跑的是长任务，一轮对话可能几十步、上百次工具调用。如果进程中途被
硬杀（看门狗重启、用户手动 pkill、系统回收后台），这一轮的进度就全丢了，
重启后 agent 完全不知道刚才在干嘛。

真实事故：agent 执行 `pkill -9 -f xlly-daemon` 想重启服务，结果把自己
（同一进程树里的 server）一起杀了，任务断在半路，重启后无人接手。

方案
----
每轮开始写一份 journal（原子写），运行中按步刷心跳；正常结束 / 报错 /
用户中断都会清标记。只有「进程被硬杀」这种情况下标记才会残留——因为
没有任何代码去清它。服务重启时读这份残留标记，就知道「上次有任务没跑完」，
据此自动续接（见 boot/resume.py）。

性能
----
流式输出每几毫秒就来一个 content chunk，如果每次都读盘 + 写盘会把 IO
打爆。所以：
- 本进程内维护一份内存缓存，读优先走缓存，不反复读盘；
- 写盘做节流（默认 3s 一次），内容更新先进缓存，到点或强制时才落盘。

安全阀
------
- 心跳超时（默认 90s 无更新）才算残留，正在跑的不算；
- 续接次数有上限（默认 3），避免「一启动就崩」的死循环；
- 只在服务启动时检查一次，不额外起线程。

存储：~/.xlly_harness/running_turn.json
"""
import json
import os
import time
import tempfile
from datetime import datetime

from .. import config

# 两次落盘至少间隔这么久，避免每步/每个流式分片都做一次 IO
_WRITE_MIN_INTERVAL = 3.0
# 内存缓存 + 最近一次落盘时间
_CACHE = {"data": None, "ts": 0.0}


def _path():
    return os.path.join(config.ROOT_DIR, "running_turn.json")


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _cfg_get(key, default):
    try:
        from .. import config_loader
        cfg = config_loader.load() or {}
        return (cfg.get("resume") or {}).get(key, default)
    except Exception:
        return default


def _stale_seconds():
    try:
        return float(_cfg_get("stale_seconds", 90) or 90)
    except Exception:
        return 90.0


def _max_attempts():
    try:
        return int(_cfg_get("max_attempts", 3) or 3)
    except Exception:
        return 3


def _write(data, force=False):
    """原子写 journal。force=False 时按 _WRITE_MIN_INTERVAL 节流。"""
    now = time.time()
    if not force and now - _CACHE["ts"] < _WRITE_MIN_INTERVAL:
        return False
    p = _path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                # [2026-10-18 修·缺 fsync] 原来 dump 完直接 replace：rename 可能先于数据落盘，
                # 断电后留下"文件在、内容是空的"（utils/io.save_json 的注释里点名过这种半成品）。
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception as _e_fsync:                    # noqa: BLE001
                    from ..quiet import note as _qnote             # noqa: PLC0415
                    _qnote(_e_fsync, "boot/journal:_write:fsync")
            os.replace(tmp, p)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        _CACHE["ts"] = now
        return True
    except Exception:
        # journal 是「尽力而为」的保险，写失败绝不能影响主流程
        return False


def _load_from_disk():
    p = _path()
    if not os.path.exists(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def read():
    """读当前 journal；优先用内存缓存，缓存为空才读盘。"""
    if _CACHE["data"] is None:
        _CACHE["data"] = _load_from_disk()
    return _CACHE["data"]


def read_fresh():
    """强制从磁盘重读（跨进程判断时用，比如启动时的残留检查）。"""
    _CACHE["data"] = _load_from_disk()
    return _CACHE["data"]


def begin(turn_id, session, workspace, text, attempt=0, resumed=False):
    """记录一轮任务开始。返回写入的 journal 字典。"""
    data = {
        "turn_id": str(turn_id or ""),
        "session": session or "default",
        "workspace": workspace or "default",
        "text": str(text or ""),
        "status": "running",
        "step": 0,
        "attempt": int(attempt or 0),
        "resumed": bool(resumed),
        "pid": os.getpid(),
        "started": _now(),
        "started_ts": time.time(),
        "heartbeat": _now(),
        "heartbeat_ts": time.time(),
        "last_tool": "",
        "last_content": "",
        "tools": [],
    }
    _CACHE["data"] = data
    _write(data, force=True)
    return data


def heartbeat(step=None, last_tool=None, last_content=None):
    """刷新心跳；更新进内存缓存，按节流落盘。"""
    d = read()
    if not d or d.get("status") != "running":
        return False
    if step is not None:
        d["step"] = int(step)
    if last_tool:
        d["last_tool"] = str(last_tool)[:200]
        tools = d.get("tools") or []
        tools.append(str(last_tool)[:200])
        d["tools"] = tools[-8:]
    if last_content:
        d["last_content"] = str(last_content)[:500]
    d["heartbeat"] = _now()
    d["heartbeat_ts"] = time.time()
    return _write(d)


def flush():
    """强制把内存里的进度落盘（重启前调用，保证续接信息是最新的）。"""
    d = read()
    if not d:
        return False
    d["heartbeat"] = _now()
    d["heartbeat_ts"] = time.time()
    return _write(d, force=True)


def finish(status="ok"):
    """一轮正常结束（或报错/被中断）：清掉标记，下次启动不会误判为残留。"""
    _CACHE["data"] = None
    _CACHE["ts"] = 0.0
    p = _path()
    try:
        if os.path.exists(p):
            os.unlink(p)
        return True
    except Exception:
        return False


def clear():
    """无条件清除标记（用户手动放弃续接时用）。"""
    return finish(status="cleared")


def _pid_alive(pid):
    """判断一个 pid 是否真的还在跑。

    [2026-09-30 fix] 不能用 os.kill(pid, 0) 一招走天下——被 pkill -9 杀掉
    的进程会变成僵尸（状态 Z），kill(pid,0) 照样返回成功。必须读
    /proc/<pid>/stat 看状态位，Z 一律算死。读不到（/proc 里没了）也算死。
    """
    if not pid:
        return False
    # [2026-10-04 fix] Windows 上没有 /proc，原来一律落进 except 被判「已死」
    # ——结果活着的进程被当成残留，两个回合可能抢同一个任务。
    # 这里补 Windows 分支：OpenProcess + GetExitCodeProcess（259=STILL_ACTIVE）。
    if os.name == "nt":
        return _win_pid_alive(pid)
    try:
        with open(f"/proc/{int(pid)}/stat", "rb") as f:
            parts = f.read().split()
        if len(parts) > 2 and parts[2] == b"Z":
            return False        # 僵尸：已经死了，只是没人收尸
    except Exception:
        return False            # /proc 里没有这个进程
    return True


def _win_pid_alive(pid):
    """Windows 的进程存活判定（与 server/app.py 同一套判据）。

    判不出来时保守返回 True：宁可少续接一次，也不要误判残留去抢任务。
    """
    try:
        import ctypes
        pid = int(pid)
    except Exception:
        return True
    try:
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFO
        if not h:
            return False          # 打不开句柄：进程已退出
        try:
            code = ctypes.c_ulong()
            ok = k.GetExitCodeProcess(h, ctypes.byref(code))
            return bool(ok) and code.value == 259
        finally:
            k.CloseHandle(h)
    except Exception:
        return True


def pending():
    """返回残留的 journal（值得续接的任务），没有就返回 None。

    判定（这里强制读盘：调用方常常是刚起来的另一个进程，缓存不可信）：
    - 标记状态是 running；
    - 写它的那个 pid 已经死了（硬杀的主场景）——僵尸也算死；
    - 或者 pid 还活着但心跳停了超过 stale_seconds（卡死/假活）。

    pid 等于当前进程时直接返回 None：那就是本进程正在跑的这轮，不是残留。
    """
    d = read_fresh()
    if not d or not isinstance(d, dict):
        return None
    # [2026-10-01 fix] schema 校验 + 字段名归一：
    # 历史数据里同一个字段有的叫 turn_id 有的叫 id，这里统一成 turn_id；
    # 缺 turn_id 或格式不对一律当「没有残留」，避免拿脏数据去投递续接。
    if not d.get("turn_id") and d.get("id"):
        d["turn_id"] = d["id"]
    if not d.get("turn_id"):
        return None
    if d.get("status") != "running":
        return None
    try:
        pid = int(d.get("pid") or 0)
    except (TypeError, ValueError):
        return None
    if pid and pid == os.getpid():
        return None
    age = time.time() - float(d.get("heartbeat_ts") or d.get("started_ts") or 0)
    if _pid_alive(pid) and age < _stale_seconds():
        # 处理它的进程还活着：别去抢，免得两个回合同时跑同一任务
        return None
    d["_age"] = int(age)
    return d


def bump_attempt():
    """续接一次，尝试计数 +1（写回 journal）。返回新的尝试次数。"""
    d = read()
    if not d:
        return 0
    d["attempt"] = int(d.get("attempt") or 0) + 1
    d["last_resume_ts"] = time.time()
    _write(d, force=True)
    return d["attempt"]


def describe(d=None):
    """把 journal 渲染成一段人话，供工具/日志用。"""
    d = d or pending()
    if not d:
        return "（没有需要续接的任务）"
    lines = [
        f"任务：{(d.get('text') or '')[:200]}",
        f"会话：{d.get('workspace')}/{d.get('session')}",
        f"中断在第 {d.get('step')} 步，尝试 {d.get('attempt', 0)}/{_max_attempts()} 次",
        f"开始于：{d.get('started')}（距今 {int(d.get('_age') or 0)}s 无心跳）",
    ]
    if d.get("last_tool"):
        lines.append(f"最后动作：{d['last_tool']}")
    if d.get("last_content"):
        lines.append(f"最后输出：{d['last_content'][:160]}")
    return "\n".join(lines)
