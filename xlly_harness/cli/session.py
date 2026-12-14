# -*- coding: utf-8 -*-
"""会话层：后端地址解析 / 拉起 / 连接 / 重连（收敛为单一实现）。

[2026-10-05 新增 · P0-2 第一步] 为什么要有这个模块
------------------------------------------------
审计发现「后端解析 + 连接 + 拉起」在**七处**各写了一遍：

    cli/repl.py:495,523,531,543   cli/fcli.py:199
    cli/wui/agent_link.py:22      cli/tui_native2.py:535
    daemon.py:47                  share.py:102
    cli/web_entry.py:11

各写各的直接恶果已经出现过：`xlly.bat` 与 `entry/run_windows.bat` 两条入口
**找到的 Python 解释器不一致**（一个探本目录、一个探 U 盘根）。

**本模块只负责"连上后端"，不碰任何终端写入。** 各 CLI 入口通过回调决定
怎么把结果显示出来，视觉差异完全保留。

继承 `repl.py` 的既有行为，一处不减：
  · 端口派生：XLLY_PORT > ttyname 哈希(8801..9000) > 8765
  · XLLY_SERVER 显式指定时不派生端口
  · 拉起时传 XLLY_PARENT_PID，后端盯着这个 PID，父进程没了就自退（防孤儿）
  · Windows 用 CREATE_NEW_PROCESS_GROUP|DETACHED_PROCESS，POSIX 用
    start_new_session
  · is_server_running 探活，超时可配

零第三方依赖。
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
from ..quiet import note as _qnote

DEFAULT_BASE = "http://127.0.0.1:8765"


# ══════════════════════════════════════════════════════
# 地址解析
# ══════════════════════════════════════════════════════
#: [P2-04] 每终端标识只算一次：同一进程内反复算必须得到同一个值。
_TERM_KEY = None


def _terminal_key():
    """稳定的「每终端」标识；拿不到返回空串。

    [P2-04] Windows 上 `os.ttyname` 不存在，原来直接退回共享 8765 ——
    多开终端会抢同一个会话槽（互相看到对方的对话）。这里补两个**同窗口稳定**
    的来源：
      1) `GetConsoleWindow()` 控制台窗口句柄：同一终端窗口内每次启动都相同
         （Windows Terminal 的每个标签页各有自己的控制台窗口）；
      2) `WT_SESSION`：Windows Terminal 的会话 GUID（窗口级兜底）。
    仍然不用 `os.getppid()`：ppid 每次启动都变，见下面的历史说明。
    """
    global _TERM_KEY
    if _TERM_KEY is not None:
        return _TERM_KEY
    key = ""
    try:
        key = os.ttyname(0) or ""    # POSIX 才有；Windows 上抛 AttributeError
    except Exception:
        key = ""
    if not key:
        # Windows：`ctypes.windll` 只在 Windows 存在，取不到就落回空串，
        # 不需要在业务代码里判断平台。
        try:
            import ctypes
            _hwnd = int(ctypes.windll.kernel32.GetConsoleWindow() or 0)
            if _hwnd:
                key = "win-console:%d" % _hwnd
        except Exception:
            key = ""
    if not key:
        _wt = str(os.environ.get("WT_SESSION") or "").strip()
        if _wt:
            key = "wt:" + _wt
    _TERM_KEY = key
    return key


def instance_port():
    """本终端应使用的服务端端口（方案 B：每终端独立实例）。

    派生规则（**稳定优先**）：
      1) 显式 XLLY_PORT 环境变量
      2) 按终端标识派生 8801..9000 —— 同一个终端窗口稳定不变
      3) 拿不到任何稳定标识时退回 8765（共享，兼容旧行为）
    显式设置了 XLLY_SERVER 时返回 None（用外部地址，不派生）。

    [2026-10-05] 原实现散在 cli/repl.py:_instance_port，本模块是唯一副本。

    [2026-10-05 **修稳定性 bug**] 原实现还有一层 `ppid-%d` 回退：
        ttyname 拿不到 -> 用 os.getppid() 派生
    但 **ppid 每个新进程都不同**，直接违反上面写的"稳定优先"。实测证据
    （Windows）：
        os.ttyname(0) -> AttributeError（Windows 的 os 模块根本没有这个函数）
        -> 每次都走 ppid 回退
        -> 同一个终端连开三次，端口分别是 8942 / 8989 / 8880
    后果：每次启动 CLI 都算出一个新端口，找不到共享后端(8765)，于是尝试
    在各自的随机端口拉起新实例 —— 后端会散落一地，还可能留下孤儿。
    ppid 回退已删除。

    [P2-04] 「Windows 没有稳定的每终端标识」这个结论是错的：控制台窗口
    句柄 / WT_SESSION 都满足「同窗口稳定、跨窗口不同」。补上之后多开终端
    不再共用 8765 那一个会话槽；只有三者都拿不到（如无控制台的守护进程）
    才退回共享端口。
    """
    env_port = os.environ.get("XLLY_PORT")
    if env_port:
        try:
            return int(env_port)
        except Exception as _e:
            _qnote(_e, "cli/session.py:70")
    if os.environ.get("XLLY_SERVER"):
        return None
    key = _terminal_key()
    if not key:
        # 拿不到稳定的每终端标识 -> 用共享端口，不要用会变的 ppid
        return 8765
    h = int(hashlib.md5(key.encode("utf-8", "ignore")).hexdigest(), 16)
    return 8801 + (h % 200)


def server_base():
    """本终端对应的服务端 base URL。"""
    explicit = os.environ.get("XLLY_SERVER")
    if explicit:
        return explicit.rstrip("/")
    port = instance_port()
    if port is None:
        return DEFAULT_BASE
    return "http://127.0.0.1:%d" % port


# ══════════════════════════════════════════════════════
# 探活 / 拉起 / 连接
# ══════════════════════════════════════════════════════
def is_running(base: str = "") -> bool:
    """后端是否在跑。探活失败一律当作"没在跑"，不抛。"""
    try:
        from ..client.api import is_server_running
        return bool(is_server_running(base or server_base()))
    except Exception:
        return False


def _wait_ready(base: str, wait: float, say) -> bool:
    """轮询后端直到就绪或超时。返回是否就绪。

    [2026-11-10 修·启动器报「后端不可达」] 从 `spawn_backend` 下沉出来，
    顺带修了判定口径：原来是「探测开始前」判截止，而一次探活在慢机器上
    要 ~2 秒（连未监听的回环端口也要 2.034 秒才拿到 RST），于是 8 秒预算
    实际只剩三次探测机会，后端冷启动一旦超过约 5.7 秒就必然判失败。
    现在先探测、后判截止，截止前发起的那次探测一定跑完；
    `wait` 默认也从 8 秒放宽到 30 秒（实测有一次冷启动 Popen 后 11.5 秒
    才初始化 logger）。
    """
    t0 = time.time()
    deadline = t0 + max(1.0, float(wait))
    next_note = 10.0
    while True:
        time.sleep(0.3)
        if is_running(base):
            say("[ok] 后端已就绪")
            return True
        if time.time() >= deadline:
            return False
        # 等待期间给进度：否则界面上只有一行「正在拉起」，30 秒像卡死。
        if time.time() - t0 >= next_note:
            say("[..] 后端仍在启动…（已等待 %.0f 秒）" % (time.time() - t0))
            next_note += 10.0


def spawn_backend(base: str = "", wait: float = 30.0, log=None,
                  assume_down: bool = False) -> bool:
    """拉起后端并等待就绪。返回是否就绪。

    log 是可选回调 log(str)，用于把过程写进各入口自己的输出区
    （本模块不直接 print，避免和调用方的渲染层打架）。

    [2026-11-10 修·启动器报「后端不可达」] 两处改动：
      1) `wait` 8 → 30 秒。原来的 8 秒连**冷启动**都盖不住：实测
         `data/logs/xlly.log` 有一次 Popen 之后 11.5 秒后端才初始化 logger
         （清空 pyc 缓存 / 磁盘被占时），`spawn_backend` 早已判超时返回
         False，前端于是显示「后端不可达：检查 XLLY_SERVER」，而后端其实
         几秒后就绪了。
      2) `assume_down=True` 时跳过函数开头那次探活。`connect()` 刚探过，
         这里再探一次是重复的；而本机连一个**未监听**的回环端口要 ~2 秒
         才拿到 RST（实测裸 socket 2.034s），一次重复探活就吃掉 1/4 窗口。
    """
    def _say(msg):
        if log:
            try:
                log(msg)
            except Exception as _e:
                _qnote(_e, "cli/session.py:119")

    base = base or server_base()
    if not assume_down and is_running(base):
        return True
    port = instance_port()
    _say("[..] 后端未运行，正在拉起（端口 %s）" % (port if port else base))
    env = dict(os.environ)
    if port:
        env["XLLY_PORT"] = str(port)
    # [2026-10-03 修 · 孤儿后端] 告诉后端「是我拉起你的」。后端会盯着这个
    # PID，它一消失后端就自己 os._exit —— 关掉终端不会留孤儿占端口。
    try:
        env["XLLY_PARENT_PID"] = str(os.getpid())
    except Exception as _e:
        _qnote(_e, "cli/session.py:134")
    # [2026-10-13 修·真 bug] 后端原来是 **stdout=DEVNULL, stderr=DEVNULL** ——
    # 它的报错全被丢进黑洞，于是"启动不了"时用户**看不到任何原因**。
    # 而后端 `server/app.py:main()` 恰恰把最要紧的诊断打在 **stderr** 上：
    #   · 「[数据根] …（来源 …）」以及两个数据根分歧的告警
    #   · 对外绑定却没配 token 时的「拒绝启动」+ 修法（raise SystemExit(2)）
    #   · 端口被占用 / import 失败时的 traceback
    # 这些全是"为什么会起不来"的唯一线索。现在改成**落盘到日志**，
    # 并在启动失败时把日志尾部显示出来（见下）。
    _logf = None
    _logpath = ""
    try:
        _d = ""
        try:
            from .. import config as _cfg0
            _d = str(getattr(_cfg0, "ROOT_DIR", "") or "")
        except Exception as _e0:                                 # noqa: BLE001
            _qnote(_e0, "cli/session.py:spawn_backend:rootdir")
        if not _d:
            _d = os.path.join(os.path.expanduser("~"), ".xlly_harness")
        os.makedirs(_d, exist_ok=True)
        _logpath = os.path.join(_d, "backend.log")
        _logf = open(_logpath, "a", encoding="utf-8", errors="replace")
        _logf.write("\n===== backend spawn %s (parent pid %s, port %s) =====\n"
                    % (time.strftime("%Y-%m-%d %H:%M:%S"), os.getpid(), port))
        _logf.flush()
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "cli/session.py:spawn_backend:log")
        _logf = None
    _tail = ""

    def _log_tail(n=25):
        """读回后端日志尾部 —— 启动失败时这就是唯一的原因说明。"""
        if not _logpath or not os.path.isfile(_logpath):
            return ""
        try:
            with open(_logpath, encoding="utf-8", errors="replace") as fh:
                return "".join(fh.readlines()[-n:])
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "cli/session.py:spawn_backend:tail")
            return ""

    try:
        subprocess.Popen(
            [sys.executable, "-m", "xlly_harness.server.app"],
            stdout=(_logf or subprocess.DEVNULL),
            stderr=(_logf if _logf is not None else subprocess.DEVNULL),
            env=env,
            start_new_session=True,
            creationflags=(0x08000000 if sys.platform == "win32" else 0))
    except Exception as e:
        # 连进程都起不来（解释器坏了 / 权限 / 磁盘满）—— 这是最恶劣的一种，
        # 原来只说一句"拉起失败: xxx"，现在把可操作的信息一并说清。
        _say("[!!] 拉起失败: %s" % e)
        _say("     解释器: %s" % sys.executable)
        if _logpath:
            _say("     后端日志: %s" % _logpath)
        return False
    # [2026-10-18 修·句柄泄漏] 日志句柄只用于给子进程重定向（子进程已 dup），父进程必须关：
    # 否则每 spawn 一次泄漏一个 fd；Windows 上还会一直锁着 backend.log（删/轮转会失败）。
    try:
        if _logf is not None:
            _logf.close()
    except Exception as _e_close:                                # noqa: BLE001
        _qnote(_e_close, "cli/session.py:spawn_backend:close-log")
    if _wait_ready(base, wait, _say):
        return True
    _say("[!!] 后端启动超时（等了 %.0f 秒、端口 %s）" % (wait, port if port else base))
    _tail = _log_tail()
    if _tail.strip():
        _say("     —— 后端日志尾部（这才是真正的原因）——")
        for _ln in _tail.rstrip().splitlines()[-15:]:
            _say("     | %s" % _ln)
    if _logpath:
        _say("     完整日志: %s" % _logpath)
    return False


def connect(base: str = "", log=None, spawn: bool = False, wait: float = 30.0):
    """创建客户端。返回 (client, alive)。

    spawn=False（默认）：只探测，不主动拉起——把"要不要拉起"留给调用方，
    因为 TUI / CLI / daemon 的策略不同。
    client 一定非 None（即使后端没起），调用方可用 alive 判断。

    wait 默认 30 秒（[2026-11-10] 8 → 30），理由见 `spawn_backend`。
    """
    base = base or server_base()
    try:
        from ..client.api import XllyClient
    except Exception as e:
        if log:
            try:
                log("[!!] 无法加载后端客户端：%s: %s" % (type(e).__name__, e))
            except Exception as _e:
                _qnote(_e, "cli/session.py:170")
        return None, False
    try:
        client = XllyClient(base)
    except Exception as e:
        if log:
            try:
                log("[!!] 客户端构造失败：%s: %s" % (type(e).__name__, e))
            except Exception as _e:
                _qnote(_e, "cli/session.py:179")
        return None, False
    alive = is_running(base)
    if not alive and spawn:
        # 上面刚探过：让 spawn_backend 别再重复探一次（慢机器上每次 ~2 秒）
        alive = spawn_backend(base, wait=wait, log=log, assume_down=True)
    return client, alive


def _adopt_parent(base: str = "") -> bool:
    """让后端父进程看门狗改盯当前进程（best-effort，绝不抛）。

    [2026-10-22 · 自重启链路] 后端被 launcher 重启后已和旧客户端脱钩：
    不接管看门狗，关掉当前客户端就会留下孤儿后端；接管的另一面是
    「客户端进程退出 -> 后端自退」。失败（旧后端没这路由 / 网络瞬断）
    一律静默，不影响重连结果。
    """
    try:
        from ..client.api import XllyClient
        r = XllyClient(base or server_base()).adopt_parent(os.getpid())
        return bool(isinstance(r, dict) and r.get("ok"))
    except Exception as e:                                       # noqa: BLE001
        _qnote(e, "cli/session.py:_adopt_parent")
        return False


def reconnect(base: str = "", log=None, quiet: bool = False):
    """断线重连：探活 -> 不在就拉起 -> 等就绪。返回是否恢复。

    对应 repl.py 的 _reconnect()。运行中后端重启/崩溃后，若不重连，
    用户看起来就是"无法输入"。

    [2026-10-22] 恢复成功后 best-effort 接管后端父进程看门狗
    （adopt_parent(os.getpid())）；接管失败不影响返回值。
    """
    def _say(msg):
        if not quiet and log:
            try:
                log(msg)
            except Exception as _e:
                _qnote(_e, "cli/session.py:198")

    base = base or server_base()
    if is_running(base):
        _adopt_parent(base)
        return True
    _say("[..] 后端无响应，正在自动重连…")
    if spawn_backend(base, log=log if not quiet else None, assume_down=True):
        _say("[ok] 后端已恢复，继续")
        _adopt_parent(base)
        return True
    _say("[!!] 后端重连失败，请手动运行 xlly-server")
    return False


def resubscribe(client, old_turn_id: str = "", log=None,
                expected_session: str = "") -> dict:
    """旧回合随重启丢失后，自动接续服务端的回合。

    返回 {"turn_id": <str>, "how": "active"|"resumed"|"", "session": <str>}：
      · how="active"  —— 服务端已有在跑的回合，直接接上（重启时服务端
        _bootstrap 可能已自己 check_and_resume，此时 pending 会被判成
        「pid 等于自己 = 非残留」而返回空，所以必须**先查活跃回合**）；
      · how="resumed" —— 没有活跃回合，但找到待接续残留并成功续上；
      · turn_id="" 且 how="" —— 确实没有可接续的回合，调用方应提示用户
        重新发送上一条。
      · session 是接上的回合所属会话（调用方可用来校验是不是当前会话），
        空字符串表示未知；为兼容既有调用方，turn_id/how 键名与含义不变。
    [2026-10-22 · Lead 复核] 服务端 active_turns 是**全进程所有会话**的
    活跃回合（WebUI / goal 引擎续跑 / 另一端 TUI 都可能在里面）。因此选
    回合时按 client.status() 的当前会话优先匹配，匹配不到才退回「第一个」
    （旧行为），避免 TUI 接错会话、渲染别人的输出。
    [2026-11-07 · P2-14 修·跨会话后门] `expected_session` 由调用方给出
    「发起那一轮时所在的会话」。给了它以后**只认这个会话的回合**：当前会话
    没有可接续回合时宁可返回空，也绝不退回去接其他会话的（旧行为会把别人
    的输出接进本会话）。不给（默认空）时保留旧行为，兼容既有 CLI / 脚本
    调用方；TUI 必须显式传，见 `tui_reconnect._resubscribe_turn`。
    所有异常一律吞掉返回空结果，绝不向调用方抛。日志只走 log 回调
    （中文简短），本函数不 print、不 import UI 模块。
    """
    def _say(msg):
        if log:
            try:
                log(msg)
            except Exception as _e:                              # noqa: BLE001
                _qnote(_e, "cli/session.py:resubscribe:log")

    empty = {"turn_id": "", "how": "", "session": ""}
    try:
        if client is None:
            return empty
        # a. 重连（内含接管后端看门狗）
        if not reconnect(quiet=True, log=log):
            _say("[..] 后端重连失败，本回合暂无法接续")
            return empty
        # b. 先看服务端有没有正在跑的回合。优先挑「当前会话」的回合：
        #    多界面/多端共用同一后端时，别的会话也在跑，不能随便抓第一个。
        new_tid = ""
        new_sess = ""
        try:
            cur_sess = str(expected_session or "")
            if not cur_sess:
                try:
                    _st = client.status(retries=0)
                    if isinstance(_st, dict):
                        cur_sess = str(_st.get("session") or "")
                except Exception as _e:                              # noqa: BLE001
                    _qnote(_e, "cli/session.py:resubscribe:status")
            act = client.active_turns(wait_seconds=5)
            cands = []
            for t in ((act or {}).get("turns") or []):
                if not isinstance(t, dict):
                    continue
                tid = str(t.get("id") or t.get("turn_id") or "")
                if tid:
                    cands.append((tid, str(t.get("session") or "")))
            if expected_session:
                # 发起会话是硬约束：只认它自己的回合，匹配不到就空手而归。
                for tid, tsess in cands:
                    if tsess == expected_session:
                        new_tid, new_sess = tid, tsess
                        break
                if not new_tid and cands:
                    _say("[..] 会话 %s 没有续跑中的回合，已拒绝接续其他会话的回合"
                         % expected_session)
            elif cands:
                new_tid, new_sess = cands[0]      # 旧行为：没有会话信息时取第一个
                if cur_sess:
                    for tid, tsess in cands:
                        if tsess == cur_sess:
                            new_tid, new_sess = tid, tsess
                            break
                    else:
                        _say("[..] 当前会话 %s 没有续跑中的回合，暂接其他会话回合"
                             % cur_sess)
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "cli/session.py:resubscribe:active")
        if new_tid:
            _say("[ok] 服务端已在续跑，接上回合 %s%s"
                 % (new_tid, ("（会话 %s）" % new_sess) if new_sess else ""))
            return {"turn_id": new_tid, "how": "active", "session": new_sess}
        # c. 没有活跃回合，再看有没有待接续的残留（pending_turn 自带本地兜底）
        try:
            p = client.pending_turn()
            if isinstance(p, dict) and p.get("pending"):
                _t = p.get("turn") or {}
                _psess = str(_t.get("session") or p.get("session") or "")
                # [P2-14] 待接续回合若明确属于别的会话，拒绝接续（不能把
                # 上个会话的残局接进本会话接着渲染）。
                if (expected_session and _psess
                        and _psess != expected_session):
                    _say("[..] 待接续回合属于会话 %s，不是发起会话 %s，已拒绝接续"
                         % (_psess, expected_session))
                    return empty
                tid = str(_t.get("turn_id") or p.get("turn_id")
                          or old_turn_id or "")
                r = client.resume_turn(tid)
                new_tid = str((r or {}).get("turn_id") or "") if isinstance(
                    r, dict) else ""
                if new_tid:
                    new_sess = str((r or {}).get("session") or _psess or "")
                    _say("[ok] 已接续，新回合 %s" % new_tid)
                    return {"turn_id": new_tid, "how": "resumed",
                            "session": new_sess}
                _say("[..] 续接请求未返回新回合：%s"
                     % str((r or {}).get("error") or "无响应"))
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "cli/session.py:resubscribe:pending")
        _say("[*] 确实没有待接续的任务，请把上一条重新发一次")
        return empty
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "cli/session.py:resubscribe")
        return empty


def describe(base: str = "") -> str:
    """给 /status 之类用的可读摘要。"""
    base = base or server_base()
    port = instance_port()
    return ("后端地址 : %s\n"
            "实例端口 : %s\n"
            "运行状态 : %s\n"
            "XLLY_SERVER 显式指定: %s"
            % (base, port if port else "(外部地址)",
               "在跑" if is_running(base) else "未响应",
               bool(os.environ.get("XLLY_SERVER"))))
