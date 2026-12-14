"""XLLY 守护进程：看门狗 + 通知栏常驻。"""

# [2026-10-11 修] 这个作用域里用了 _qnote(_e, ...) 但没绑定它 ——
# except 真触发时就是 NameError（静态扫描抓到 29 处，全在这一类）。
try:
    from ..quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None

import os
import sys
import time
import signal
import shutil
import subprocess
import urllib.request
import json
from datetime import datetime
from .. import config, logger

STATE = {
    "stopped": False,
    "restarts": 0,
    "last_ok": None,
    "started": datetime.now().isoformat(),
}


def _sh(cmd, timeout=5):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return -1, str(e)


def _server_base():
    """服务端地址。

    [2026-10-02 新增] 多实例隔离时由 XLLY_SERVER 指定；默认仍是
    127.0.0.1:8765。守护进程必须跟客户端指向同一个实例，否则它守的是
    别人的服务——两个实例的看门狗会互相打架。

    [2026-10-04 fix] 补认 XLLY_PORT。原实现只看 XLLY_SERVER，而 CLI 派生
    实例用的是 XLLY_PORT（8801~9000 那套），于是守护进程永远按 8765 去找
    服务、永远找不到、每轮都判「后端挂了」并抢着拉一个 8765 的空转后端。
    实测证据：本终端 XLLY_PORT=8922（服务一直正常），却同时存在一个
    `server.app --port 8765` 的多余进程，父进程正是 xlly-daemon。

    解析顺序：XLLY_SERVER > XLLY_PORT > 8765。
    """
    srv = os.environ.get("XLLY_SERVER")
    if srv:
        return srv.rstrip("/")
    port = str(os.environ.get("XLLY_PORT") or "").strip()
    if port.isdigit():
        return "http://127.0.0.1:" + port
    return "http://127.0.0.1:8765"


def _server_running():
    try:
        req = urllib.request.Request(_server_base() + "/v1/status")
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def _restart_in_progress(ttl=60):
    """是否正处于「计划性重启」窗口。

    [2026-10-04 新增 · 修双主冲突]
    背景：restart_safely 会让重启脚本杀掉旧后端再起新的，中间有 1~3 秒
    空窗；而本看门狗每轮都探 /v1/status，一旦探到不通就抢着自己
    _start_server()。于是同一时刻有两个进程都认为自己该拉起后端，
    抢同一个端口 —— 客户端连上的可能不是重启脚本起的那个，表现为
    「一直等待后端重启中」直到超时。

    解法：主权归重启器。标记文件在，看门狗就只观望、不动手。
    标记由 restart_safely 写、由新后端启动时清除（见 server/app.py），
    生命周期正好覆盖空窗期。

    为什么要 ttl：标记万一因异常没被清掉，会让守护永久失效——那比冲突
    更糟。所以只认 60 秒内的标记，过期即视为陈旧、照常履职。
    """
    try:
        from .. import config as _cfg
        p = os.path.join(_cfg.ROOT_DIR, "restart.pending")
        if not os.path.exists(p):
            return False
        age = time.time() - os.path.getmtime(p)
        if age > ttl:
            logger.warn(f"restart.pending 已陈旧（{int(age)}s），忽略",
                        tag="daemon")
            return False
        return True
    except Exception:
        return False


def _start_server():
    logger.info("启动 xlly-server", tag="daemon")
    log_dir = os.path.join(config.ROOT_DIR, "logs")
    os.makedirs(log_dir, exist_ok=True)
    try:
        f = open(os.path.join(log_dir, "server.log"), "a", encoding="utf-8", errors="replace")
        import sys as _sys
        from pathlib import Path as _P
        cmd = [_sys.executable, "-m", "xlly_harness.server.app"]
        # [2026-10-02] 多实例：把本实例的端口传给子进程，否则新服务会去抢
        # 默认的 8765，跟主实例冲突（表现为「端口被占用」反复重试）。
        _tail = _server_base().rsplit(":", 1)
        if len(_tail) == 2 and _tail[1].isdigit():
            cmd += ["--port", _tail[1]]
        # [2026-10-04 fix] cwd 原来写死 ~/xlly-harness，而项目目录早已改名成
        # ~/xlly-agent。目录不存在时 Popen 会直接抛 FileNotFoundError，也就是
        # daemon 抢拉起来的后端根本没起来。改为走平台适配层的 get_agent_dir()，
        # 与 scripts/daemon_keeper.sh 的修复保持同一口径（先认新名，再回退旧名）。
        try:
            from ..platforms import get_platform_adapter as _gpa
            _cwd = _gpa().get_agent_dir()
        except Exception:
            _cwd = str(_P.home() / "xlly-agent")
        proc = subprocess.Popen(
            cmd,
            stdout=f, stderr=subprocess.STDOUT,
            start_new_session=True,
            cwd=_cwd,
        )
        # [2026-10-18 修·句柄泄漏] 子进程已 dup stdout；父进程不关会泄漏 fd，
        # Windows 上还一直锁着 server.log（日志删不掉 / 轮转失败）。
        try:
            f.close()
        except Exception as _e_close:                            # noqa: BLE001
            logger.warn(f"关闭 server.log 句柄失败：{_e_close}", tag="daemon")
        return proc
    except Exception as e:
        logger.error(f"启动 xlly-server 失败：{e}", tag="daemon")
        return None


def _kill_zombie():
    # [2026-09-29 fix] 本模块启动 server 用的是
    #   python -m xlly_harness.server.app   （见 _start_server）
    # 而这里只杀 "xlly-server"，两者 cmdline 不同 -> 杀不掉自己起的
    # 服务，导致僵尸进程堆积、8765 端口被旧进程占住，新代码不生效。
    for pat in ("xlly-server", "xlly_harness.server.app"):
        _sh(["pkill", "-f", pat], timeout=3)
    time.sleep(1)


def _saas_alive() -> bool:
    """SaaS 网关（8780）是否在跑。"""
    try:
        import urllib.request
        with urllib.request.urlopen("http://127.0.0.1:8780/healthz",
                                    timeout=2) as r:
            return getattr(r, "status", 200) == 200
    except Exception:
        return False


def _notify(title, content, actions=None):
    if not shutil.which("termux-notification"):
        return
    # [2026-10-02] 通知栏「Web」按钮：直接打开 SaaS（8780），没起才回退内置。
    # action 由 dash -c 执行且【丢失 PATH】，所以必须用 termux-open-url 绝对路径。
    _opener = shutil.which("termux-open-url") or "termux-open-url"
    _web = ("http://127.0.0.1:8780/" if _saas_alive()
            else "http://127.0.0.1:8765/")
    # 无条件重发（不依赖 termux-notification-list）
    cmd = ["termux-notification",
           "--title", title,
           "--content", content[:400],
           "--id", "xlly-daemon",
           "--priority", "high",
           "--group", "xlly",
           "--ongoing",
           "--button1", "输入",
           "--button1-action", "xlly-btn-input",
           "--button2", "TUI",
           "--button2-action", "xlly-btn-tui",
           "--button3", "Web",
           "--button3-action", "%s '%s'" % (_opener, _web)]
    try:
        subprocess.run(cmd, check=False, timeout=15,
                       capture_output=True, text=True)
    except subprocess.TimeoutExpired:
        pass
    except Exception as e:
        logger.error(f"通知异常：{e}", tag="daemon")



def _get_status():
    try:
        req = urllib.request.Request("http://127.0.0.1:8765/v1/status")
        with urllib.request.urlopen(req, timeout=3) as r:
            return json.loads(r.read())
    except Exception:
        return None


def _get_battery():
    if not shutil.which("termux-battery-status"):
        return None
    try:
        r = subprocess.run(["termux-battery-status"],
                           capture_output=True, text=True,
                           timeout=3, stdin=subprocess.DEVNULL)
        return json.loads(r.stdout).get("percentage")
    except Exception:
        return None


def _update_notification():
    st = _get_status()
    bat = _get_battery()

    if st:
        title = f"XLLY · {st.get('model', '?')}"
        parts = []
        parts.append(f"会话 {st.get('session', 'default')}")
        if bat is not None:
            parts.append(f"电量 {bat}%")
        if STATE["restarts"]:
            parts.append(f"自愈 {STATE['restarts']} 次")
        content = " · ".join(parts)
    else:
        title = "XLLY · 后端离线"
        content = "看门狗正在尝试重启"
    _notify(title, content)


def _touch_heartbeat():
    """写心跳时间戳。

    [2026-10-02 新增] daemon_keeper.sh 判活有两条标准：进程在 + 心跳新鲜。
    只有一个进程名是不够的——卡死的进程名还在，但已经不能干活了。
    """
    try:
        p = os.path.join(config.ROOT_DIR, "daemon.heartbeat")
        with open(p, "w", encoding="utf-8") as f:
            f.write(datetime.now().isoformat())
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "boot/daemon:heartbeat")


def _keeper_script():
    """keeper 脚本路径（通知栏守护的点火器）。

    注意：不能用 config.ROOT_DIR —— 那是数据目录（~/.xlly_harness），
    keeper 脚本在项目根下的 scripts/。这里从本文件位置反推项目根：
    xlly_harness/boot/daemon.py -> 上溯三级。
    """
    here = os.path.dirname(os.path.abspath(__file__))      # xlly_harness/boot
    # [2026-10-02 W1] 代码目录走适配层（XLLY_AGENT_DIR > XLLY_ROOT/xlly-harness
    # > 由本文件上溯 > ~/xlly-harness），便携盘上不再需要靠层数猜。
    try:
        from ..platforms import safe_get_platform_adapter
        _ad = safe_get_platform_adapter()
        if _ad is not None:
            return os.path.join(_ad.get_agent_dir(), "scripts", "daemon_keeper.sh")
    except Exception as _e:
        _qnote(_e, "boot/daemon.py:253")
    root = os.path.dirname(os.path.dirname(here))          # 项目根
    return os.path.join(root, "scripts", "daemon_keeper.sh")


def _keeper_alive() -> bool:
    """keeper 是否活着：看 keeper.lock 里的 pid 是否还在。

    [2026-10-02 W1] 两处修正，都是「便携 / 跨平台」必修项：
    1) 锁路径原来写死 `~/.xlly_harness`。keeper 脚本写的是 XLLY_DATA 下的锁
       （已同步改造），便携盘上两者不是同一个目录 → 永远读不到 →
       判定「keeper 不在」→ 反复重复拉起。现改用 config.ROOT_DIR。
    2) 探活用 `os.kill(pid, 0)`。Windows 上 os.kill 对非 CTRL_* 信号一律走
       TerminateProcess —— **探活会变成击杀**（实测直接终止进程组）。
       改为适配层的 process_alive()。
    """
    try:
        lock = os.path.join(config.ROOT_DIR, "keeper.lock")
        with open(lock, "r", encoding="utf-8") as f:
            pid = int((f.read() or "0").strip() or "0")
        if pid <= 0:
            return False
        from ..platforms import safe_get_platform_adapter
        ad = safe_get_platform_adapter()
        if ad is None:
            return False
        return ad.process_alive(pid)
    except Exception:
        return False


def _ensure_keeper():
    """反向看门狗：keeper 挂了就把它拉回来，消除单点。

    keeper 负责守 daemon；可万一 keeper 自己被杀（清后台、误杀），就没人
    再守它了，只能等下次开机。这里让 daemon 反过来按分钟级频率确认 keeper
    还在，不在就用一个独立会话拉一个新的 —— 两边互守，谁都挂不掉。

    [2026-10-02 W1] 两处收口：
    - `if os.name == "nt"` → `adapter.has_bash()`：业务层问的是「能不能跑
      这个 .sh 功能」，不是「是不是 Windows」；
    - 拉起方式（新会话/cluster flags）与 cwd/env 全部由适配层给，
      不再写 start_new_session / `["bash", script]` 这类平台字面量。
    """
    try:
        from ..platforms import safe_get_platform_adapter
        ad = safe_get_platform_adapter()
    except Exception:
        ad = None
    if ad is None or not ad.has_bash():
        return False
    script = _keeper_script()
    if not os.path.exists(script):
        return False
    if _keeper_alive():
        return False
    try:
        p = ad.start_background_process(
            [ad.bash_path(), script],
            cwd=ad.get_agent_dir(),
            log=os.path.join(config.ROOT_DIR, "logs", "keeper.log"))
        if p is None:
            logger.error("拉起 keeper 失败：无法创建后台进程", tag="daemon")
            return False
        logger.info("keeper 不在，已重新拉起", tag="daemon")
        return True
    except Exception as e:
        logger.error("拉起 keeper 失败：%s" % e, tag="daemon")
        return False


def _watchdog_loop():
    fail_streak = 0
    # [2026-09-30] 运行期巡检：看门狗只管"server 还活着"，管不了
    # "功能还在不在"。这里每隔若干轮跑一次行为自检，异常累计到阈值就
    # 推一条系统通知——把"失败会自己叫"从"改代码时"延伸到"任何时候"。
    health_every = 45          # 每 45 轮 ≈ 6 分钟（每轮 8s）
    health_tick = 0
    keeper_every = 15          # 每 15 轮 ≈ 2 分钟查一次 keeper（互守，消单点）
    keeper_tick = 0
    health_fails = {}
    # [2026-11-03 P3-A] 回合卡步巡检：每 30 轮 ≈ 4 分钟看一次 journal，
    # 只报告（日志 + 通知），不杀进程、不重启。
    stall_every = 30
    stall_tick = 0
    stall_state = {}
    # [2026-11-09 补] data 备份触发：启动时查一次，之后每 60 轮（≈8 分钟）判一次
    # 是否已过 _maybe_data_backup 里的间隔（默认 24h，可用环境变量改）。
    # 真正执行是同步拷贝，期间本循环被占住（见 DATA-BACKUP.md 的并发说明）。
    backup_every = 60
    backup_tick = 0

    while not STATE["stopped"]:
        _touch_heartbeat()
        try:
            if _server_running():
                fail_streak = 0
                STATE["last_ok"] = datetime.now().isoformat()
            else:
                fail_streak += 1
                logger.warn(f"server 无响应（连续 {fail_streak} 次）",
                            tag="daemon")
                if fail_streak >= 3:
                    # [2026-10-04 修双主冲突] 先问一句「是不是计划性重启」。
                    # restart.pending 在，说明 restart_safely 正按自己的节奏
                    # 杀旧起新，这时候看门狗插手就是抢端口、制造第二个后端。
                    if _restart_in_progress():
                        logger.info("检测到计划性重启（restart.pending），"
                                    "看门狗暂不介入", tag="daemon")
                        fail_streak = 0
                    else:
                        logger.error("连续 3 次失败，重启 server", tag="daemon")
                        _kill_zombie()
                        _start_server()
                        STATE["restarts"] += 1
                        fail_streak = 0
                        time.sleep(5)
            _update_notification()

            # 反向守护：keeper 不在就拉回来
            keeper_tick += 1
            if keeper_tick >= keeper_every:
                keeper_tick = 0
                _ensure_keeper()

            health_tick += 1
            if health_tick >= health_every:
                health_tick = 0
                _health_patrol(health_fails)

            stall_tick += 1
            if stall_tick >= stall_every:
                stall_tick = 0
                _stall_patrol(stall_state)

            # [2026-11-09 补] data 备份按间隔判断，而不是只在启动时跑一次；
            # 只在 daemon 进程里生效（TUI/CLI-only 不会自动备份，见文档）。
            backup_tick += 1
            if backup_tick >= backup_every:
                backup_tick = 0
                _maybe_data_backup()
        except Exception as e:
            logger.error(f"看门狗异常：{e}", tag="daemon")
        time.sleep(8)


def _health_patrol(fails):
    """跑一次行为自检；同一项连续 3 次都异常才通知（避免偶发抖动打扰）。"""
    try:
        from ..health import run_all
    except Exception as e:
        logger.error(f"巡检加载失败：{e}", tag="daemon")
        return
    try:
        passed, failed, results = run_all()
    except Exception as e:
        logger.error(f"巡检执行失败：{e}", tag="daemon")
        return

    if not failed:
        if fails:
            fails.clear()
        return

    newly = []
    for r in failed:
        name = r["name"]
        fails[name] = fails.get(name, 0) + 1
        if fails[name] == 3:            # 连续第 3 次才报
            newly.append(r)
    logger.warn(f"运行期巡检：{passed}/{len(results)} 通过，"
                f"持续异常 {[r['name'] for r in newly] or '（累积中）'}",
                tag="daemon")
    if newly:
        body = "；".join(f"{r['name']}：{r['detail'][:60]}" for r in newly)
        _notify("XLLY 巡检发现异常",
                f"{len(newly)} 项连续 3 次异常 — {body}")


def _stall_patrol(state):
    """[2026-11-03 P3-A] 回合卡步巡检：只报告，不杀进程。

    去重：同一个 (turn_id, step) 只通知一次；恢复正常则清空状态。
    真正的「停下来/恢复」由人的决定或 boot/resume 续接完成，看门狗不越权。
    """
    try:
        from . import watchdog
        res = watchdog.patrol()
    except Exception as e:                                     # noqa: BLE001
        logger.error(f"进度巡检失败：{e}", tag="daemon")
        return
    st = res.get("state")
    if st != "stalled":
        if state:
            state.clear()
        if st == "leftover":
            logger.info("看门狗：%s" % res.get("reason"), tag="daemon")
        return
    snap = res.get("snapshot") or {}
    sig = (snap.get("turn_id"), snap.get("step"))
    if state.get("sig") == sig:
        return
    state["sig"] = sig
    logger.warn("看门狗：%s" % res.get("reason"), tag="daemon")
    try:
        _notify("XLLY 回合卡步", str(res.get("reason") or "")[:120])
    except Exception as _e:                                    # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e, "boot/daemon:_stall_patrol:notify")


def _signal_handler(signum, frame):
    STATE["stopped"] = True
    logger.info(f"收到信号 {signum}，退出守护进程", tag="daemon")
    try:
        if shutil.which("termux-notification-remove"):
            subprocess.run(["termux-notification-remove", "xlly-daemon"],
                           check=False, timeout=3)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "boot/daemon:167")


def _maybe_data_backup():
    """[2026-11-09 新增·data 自动备份] 便携根 data/ 的独立备份。

    与上面的"代码快照"备份是两件事：那边（tools/self_upgrade）管 xlly_harness/
    源码，这里管 data/ 下的会话、history.db、lessons、上传件 —— 此前**没有任何
    自动备份**。默认**关闭**：保留期要人拍板，无人值守地无限增长比不备份更糟。

    触发：守护进程启动时查一次，之后每 60 轮（≈8 分钟）判断一次"距上次成功
    是否超过间隔"；只有超过才真正执行。间隔由
    ``XLLY_DATA_BACKUP_INTERVAL_HOURS`` 配置（默认 24）。**只有 daemon 会触发**，
    只用 TUI / 只跑 CLI 的部署不会自动备份（启动横幅会提示当前状态）。
    ``XLLY_DATA_BACKUP_KEEP=N`` 只生成轮转预演，不删除。失败不影响守护进程启动，
    但会写 ``state.json`` 并在下一次 TUI/CLI 启动横幅显示。
    """
    try:
        from ..data_backup import maybe_auto_backup
        _keep = None
        _raw = (os.environ.get("XLLY_DATA_BACKUP_KEEP") or "").strip()
        if _raw:
            try:
                _keep = int(_raw)
            except ValueError:
                logger.warn("XLLY_DATA_BACKUP_KEEP 不是整数，按不轮转处理：%r"
                            % _raw, tag="daemon")
        _hours = 24.0
        _raw_h = (os.environ.get("XLLY_DATA_BACKUP_INTERVAL_HOURS") or "").strip()
        if _raw_h:
            try:
                _hours = float(_raw_h)
                if _hours <= 0:
                    raise ValueError("必须大于 0")
            except ValueError:
                _hours = 24.0
                logger.warn("XLLY_DATA_BACKUP_INTERVAL_HOURS 无效，按 24h 处理：%r"
                            % _raw_h, tag="daemon")
        _dr = maybe_auto_backup(interval_hours=_hours, keep=_keep)
        if _dr.get("ok") and _dr.get("backup_dir"):
            logger.info("data 备份完成：%s（%.1fs）"
                        % (_dr["backup_dir"], _dr.get("duration_seconds") or 0),
                        tag="daemon")
        elif _dr.get("error"):
            logger.info("data 备份失败：%s" % _dr["error"], tag="daemon")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "boot/daemon:data-backup")


def run():
    """守护进程主入口。"""
    signal.signal(signal.SIGTERM, _signal_handler)
    signal.signal(signal.SIGINT, _signal_handler)

    logger.info("XLLY 守护进程启动", tag="daemon")
    print("🐋 XLLY 守护进程")
    print(f"  日志：{logger.log_file()}")
    print("  通知：通知栏显示 XLLY 状态（点击打开 Web UI）")
    print("  看门狗：每 30 秒检查一次，崩溃自动重启")
    print("  Ctrl+C 退出")
    print()

    # ── [2026-10-05 修 857 次重启死循环] 立刻写第一次心跳 ──────────
    # 原来心跳只在 _watchdog_loop() 的开头写，而那之前要跑：
    #     prune_backups() -> _start_server()+sleep(3) -> _start_perc()
    #     -> _update_notification()x2 + sleep(1)
    # 实测（手机）从进程启动到第一次写心跳 **约 145 秒**，而 keeper 的
    # STALE 阈值只有 90 秒 —— 于是 keeper 每次都判定"心跳过期（疑似卡死）"，
    # pkill 掉这个**正在启动**的 daemon 再拉一个新的，新的一样来不及写，
    # 无限循环。daemon.log 里「守护进程退出」累计 857 次、日志涨到 320KB。
    #
    # 修法：进程一起来就先落一次心跳，让 keeper 立刻看到"这个 daemon 是新的"。
    # 后续由 _watchdog_loop() 每轮刷新。
    _touch_heartbeat()

    # [2026-10-02 改] 原来只有按需模式：空闲时引用计数归零就释放唤醒锁，
    # 于是 Android doze 会把守护进程冻结回收——「自己嗝屁」的机制。
    # 现在守护进程全程常驻持锁，不再释放。
    try:
        from ..power import wakelock as _wl
        _wl.force_release()
        if _wl.hold_resident("daemon"):
            print("  wakelock：常驻（守护进程存活期间不放锁）")
        else:
            print("  wakelock：不可用（缺 termux-wake-lock）")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "boot/daemon:189")

    # [2026-09-30] 启动时做一次备份轮转：备份目录只增不减，
    # auto-edit 每次改自己代码都留一份，实测累积到 373 条目 / 740MB。
    # 放在启动而不是每次 _backup() 后，是为了不让每个编辑都去遍历
    # 整个备份目录（那是几百 MB 的 walk）。失败不影响启动。
    try:
        from ..tools.self_upgrade import prune_backups, backup_usage
        u0 = backup_usage()
        if u0["entries"] > 120:
            r = prune_backups(dry_run=False)
            logger.info(f"备份轮转：{r['before_entries']} -> {r['after_entries']} 条目，"
                        f"释放 {r['freed_mb']}MB", tag="daemon")
            print(f"  备份轮转：释放 {r['freed_mb']}MB"
                  f"（{r['before_entries']} -> {r['after_entries']} 条目）")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "boot/daemon:prune")

    # [2026-11-09 新增·data 自动备份] 与代码快照备份相互独立，默认关闭；
    # 细节与开关见 _maybe_data_backup()。
    _maybe_data_backup()

    if not _server_running():
        # [2026-10-04 修双主冲突] 同上：处于计划性重启窗口时不抢着起后端，
        # 交给重启脚本，看门狗只等结果。
        if _restart_in_progress():
            print("  检测到计划性重启（restart.pending），看门狗不介入，等新后端就绪")
        else:
            print("  启动 xlly-server...")
            _start_server()
            time.sleep(3)

    # 启动通知监听
    try:
        from .. import config_loader
        cfg = config_loader.load()
        if (cfg.get("perception") or {}).get("enabled", False):
            from ..perception import start as _start_perc
            _start_perc()
            print("  通知监听：已启动")
        else:
            print("  通知监听：未启用（在 config.toml 加 [perception] enabled=true）")
    except Exception as e:
        print(f"  通知监听启动失败：{e}")

    # [2026-10-17 新增·v2 M6] agent's lang：UDP 信标自动发现（设计稿 §5.6.1）。
    # 默认关；打开才起监听线程（一并发自己的信标）。失败只提示，不挡守护进程启动。
    try:
        from ..agents_lang import discovery as _dis
        if _dis.mode() == "broadcast":
            _dis.Listener().start()
            print("  agent 发现：UDP 信标已启动（端口 %d，每 %ds 一发）"
                  % (_dis.cfg_port(), _dis.cfg_interval()))
        else:
            print("  agent 发现：未启用（[agents] discovery=broadcast 打开）")
    except Exception as e:                                       # noqa: BLE001
        print(f"  agent 发现启动失败：{e}")

    _update_notification()
    # 再补一次，确保通知送达
    time.sleep(1)
    _update_notification()
    print("  已就绪，进入守护循环")
    print()

    try:
        _watchdog_loop()
    finally:
        print("守护进程退出")


if __name__ == "__main__":
    run()
