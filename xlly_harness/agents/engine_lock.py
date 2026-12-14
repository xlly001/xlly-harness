"""引擎单写者锁：/goal /team 这类长跑引擎同一时刻只允许一个实例。

[2026-10-09 新增] 架构评审指出：`goal_mode/state.py` 的 goal_state 是**全局单槽**
（每次 run_goal 直接覆盖 steps_executed/consec_fails/tokens），`modes/state.py` 的
mode_state 也与它互不引用。而引擎现在有**两个入口**：
  · CLI：`/goal` `/team` 在前端进程里跑（slash_commands）
  · 服务端：`/v1/mode/*` 把引擎当后台任务跑（routes_mode）
两边同时跑同一个 ROOT_DIR，就是读-改-写互相覆盖：熔断计数被清零、`/goal stop`
可能把别人的目标标成 PAUSED。

这里用**独占创建**（O_CREAT|O_EXCL，两个平台都原子）实现跨进程锁，
并在文件里写清楚持有者（kind/pid/时间），便于：
  · 被拒绝的一方如实说明"谁在跑"，而不是干等或静默覆盖；
  · 进程崩溃后能自动接管（pid 不存活或超过 ttl 视为陈旧）。

失败一律 fail-open（拿不到锁信息不阻断使用），但**拿到"已被占用"这个确定性结论时
绝不放过** —— 否则这锁就白加了。
"""
from __future__ import annotations

import json
import os
import time
import uuid
from ..quiet import note as _qnote

LOCK_NAME = "engine.lock"
DEFAULT_TTL = 7200          # 2 小时：与 goal guard 的 max_seconds 对齐


def _path() -> str:
    try:
        from .. import config
        root = getattr(config, "ROOT_DIR", "") or "."
    except Exception:
        root = "."
    return os.path.join(root, LOCK_NAME)


def _proc_marker(pid=None) -> str:
    """进程**实例**标识：同一个 pid 被系统复用时这个值会变。取不到返回 ""。

    [2026-10-18 修·崩溃恢复 E2E 逮到] 原来判锁是否陈旧只看 `pid` **是否存活**。
    可 Windows（以及 Linux）会**快速复用 pid**：进程被硬杀后，紧接着启动的新进程
    很可能拿到同一个 pid，于是"死进程留下的锁"被误判成"活锁" —— 用户崩溃后
    `/goal resume` 会被挡住**直到 2 小时 TTL 过期**（E2E 实测：报
    "已有 目标模式（自续） 在跑（pid=49488）"，而那个 pid 的旧进程早被杀）。
    现在把进程创建时间也写进锁里，pid 活着但**实例不是同一个** -> 照样判陈旧接管。
    """
    try:
        pid = os.getpid() if pid is None else int(pid)
    except Exception:
        return ""
    if pid <= 0:
        return ""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if not h:
                return ""
            try:
                _c = wintypes.FILETIME()
                _e = wintypes.FILETIME()
                _k = wintypes.FILETIME()
                _u = wintypes.FILETIME()
                ok = ctypes.windll.kernel32.GetProcessTimes(
                    h, ctypes.byref(_c), ctypes.byref(_e),
                    ctypes.byref(_k), ctypes.byref(_u))
                if not ok:
                    return ""
                return "w%d" % ((_c.dwHighDateTime << 32) | _c.dwLowDateTime)
            finally:
                ctypes.windll.kernel32.CloseHandle(h)
        # POSIX：/proc/<pid>/stat 的第 22 个字段是 starttime（自 boot 起的 tick）
        with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as f:
            _tail = f.read().rsplit(")", 1)[-1].split()
        return "p%s" % (_tail[19] if len(_tail) > 19 else "")
    except Exception:
        return ""


def _alive(pid) -> bool:
    """进程是否**真的还在跑**。

    [2026-10-18 修·崩溃恢复 E2E 逮到] Windows 上"有句柄 = 能 OpenProcess"不等于活着：
    进程被 TerminateProcess 之后，只要还有别的进程（父进程/测试里的 Popen 对象）没关闭
    它的句柄，**这个 pid 依然可 OpenProcess、创建时间也照样查得到**。原来只看
    OpenProcess 是否成功，于是把"已退出但句柄未释放"的进程判成活的 —— 崩溃重启后
    那把锁就永远不陈旧，resume 被挡到 2 小时 TTL。
    现在再问一次退出码：`GetExitCodeProcess` 返回 STILL_ACTIVE(259) 才算活着。
    """
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 0:
        return False
    try:
        if os.name == "nt":
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if not h:
                return False
            try:
                code = ctypes.c_ulong(0)
                if not ctypes.windll.kernel32.GetExitCodeProcess(
                        h, ctypes.byref(code)):
                    return False
                return code.value == 259            # STILL_ACTIVE
            finally:
                ctypes.windll.kernel32.CloseHandle(h)
        from ..platforms import get_platform_adapter
        return bool(get_platform_adapter().process_alive(pid))
    except Exception:
        return False


def _holder_or_none():
    """读锁文件，返回 `(exists, info)`。

    `info is None` 而 `exists is True` 表示**文件在、内容读不出来** —— 这可能是
    创建者正处于"先建空文件、再写 JSON"的窗口里（`O_CREAT|O_EXCL` 的固有形态），
    也可能是上次崩在写之前留下的残骸。调用方必须把这两种情况分开处理。
    """
    p = _path()
    if not os.path.exists(p):
        return False, None
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return True, (d if isinstance(d, dict) else None)
    except Exception:
        return True, None


def peek() -> dict:
    """当前锁的持有者信息；没有锁返回 {}（读坏也算没有，但会被当作陈旧接管）。"""
    try:
        with open(_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _stale(info: dict, ttl: float) -> bool:
    if not info:
        return True
    try:
        started = float(info.get("started") or 0)
    except Exception:
        started = 0
    if started and (time.time() - started) > ttl:
        return True
    # [2026-10-18] 先比"进程实例"：pid 存活但已经不是同一个进程（pid 被复用）
    # 同样算陈旧 —— 否则崩溃后重启会一直被自己上一次的锁挡住直到 TTL。
    _marker = str(info.get("proc") or "")
    if _marker:
        _cur = _proc_marker(info.get("pid"))
        if not _cur or _cur != _marker:
            return True
    return not _alive(info.get("pid"))


def acquire(kind: str, ttl: float = DEFAULT_TTL):
    """尝试上锁。返回 (ok, info_or_reason)。ok=False 时第二项是占用者信息。"""
    p = _path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
    except Exception as _e:
        _qnote(_e, "agents/engine_lock.py:87")
    token = uuid.uuid4().hex[:8]
    info = {"kind": str(kind or "engine"), "pid": os.getpid(), "token": token,
            "started": time.time(),
            "since": time.strftime("%Y-%m-%d %H:%M:%S"),
            # 进程实例标识：用来识破"pid 被复用"，见 _proc_marker / _stale
            "proc": _proc_marker()}
    for _ in range(3):
        try:
            fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(info, f, ensure_ascii=False)
            return True, info
        except FileExistsError:
            _exists, cur = _holder_or_none()
            if _exists and cur is None:
                # 文件在、内容读不出来。分两种情况，判据是**文件是否为空**：
                #   · 0 字节 + 刚建（<2s）= 创建者正处于"先建空文件、再写 JSON"
                #     的窗口里 → **不许接管**（原来这里直接抢锁，两个引擎同跑）；
                #   · 非空却解析不了 = 真损坏（或写到一半崩了）→ 当陈旧处理，
                #     别让一个坏文件把功能卡死；
                #   · 空但很旧（>2s）= 上次崩在写之前留下的残骸 → 也当陈旧。
                # [2026-10-15 修·实跑发现]
                try:
                    _age = time.time() - os.path.getmtime(p)
                except Exception:
                    _age = 0.0
                try:
                    _empty = os.path.getsize(p) == 0
                except Exception:
                    _empty = False
                if _empty and _age < 2.0:
                    time.sleep(0.05)
                    continue
                cur = {}
            if cur is None:
                cur = {}
            if _stale(cur, ttl):
                # 陈旧（进程已死/超时/文件坏）→ 接管
                try:
                    os.replace(p, p + ".stale-%d" % int(time.time()))
                except Exception as _e:
                    _qnote(_e, "agents/engine_lock.py:105")
                continue
            return False, cur
        except Exception as e:
            # 拿不到确定的占用结论时 fail-open，但把原因带出去
            return True, {"kind": kind, "token": token, "degraded": str(e)}
    cur = peek()
    return False, cur


def release(token: str = "") -> bool:
    """释放锁。只释放自己的（token 匹配），避免把接管者的锁删掉。"""
    p = _path()
    cur = peek()
    if token and cur.get("token") and cur.get("token") != token:
        return False
    try:
        os.remove(p)
        return True
    except Exception:
        return False


def busy_message(kind: str, info: dict) -> str:
    who = str((info or {}).get("kind") or "另一个引擎")
    pid = (info or {}).get("pid")
    since = (info or {}).get("since") or ""
    return ("已有 %s 在跑（pid=%s%s），同一时刻只允许一个引擎实例："
            "goal_state 是全局单槽，并发会互相覆盖熔断计数与进度。\n"
            "要么等它跑完，要么先停掉它（CLI: /goal stop；接口端: /v1/mode/stop），"
            "确认进程已经不在了再重试（陈旧锁会被自动接管）。"
            % (who, pid, ("，起于 %s" % since) if since else ""))