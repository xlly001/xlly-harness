"""续接与安全重启工具。

给 agent 三个「任务连续性」相关的抓手：
  - resume_status  看有没有被中断、等着续接的任务；
  - resume_now     手动立刻续接（无视自动开关和次数上限）；
  - resume_cancel  放弃续接，清掉残留标记；
  - restart_safely 安全重启 xlly 服务：脱离进程组执行，重启后
                   boot/resume 会自动把当前这轮任务接上。

配合 boot/journal.py（落盘）与 boot/resume.py（续接判定）使用。
"""
from .registry import tool
from ..quiet import note as _qnote


@tool("resume_status", "查看有没有被中断、等待自动续接的任务")
def resume_status():
    from ..boot import resume
    st = resume.status()
    cfg = st["config"]
    head = (f"自动续接：{'开启' if cfg['auto'] else '关闭'}，"
            f"最多 {cfg['max_attempts']} 次，"
            f"续接轮{'交互' if cfg['interactive'] else '非交互'}")
    if not st["pending"]:
        return f"{head}\n当前没有待续接的任务（上一轮都正常结束了）。"
    return f"{head}\n\n待续接任务：\n{st['pending']}"


@tool("resume_now", "立即手动续接上次被中断的任务（无视自动开关与次数上限）")
def resume_now():
    from ..boot import resume
    r = resume.check_and_resume(force=True)
    if r.get("resumed"):
        return (f"[ok] 已续接第 {r['attempt']} 次，turn={r['turn_id']}，"
                f"会话 {r['workspace']}/{r['session']}。\n任务：{r['task'][:200]}")
    return f"[*] 没有可续接的任务：{r.get('reason', '未知')}"


@tool("resume_cancel", "放弃自动续接，清除残留的中断标记")
def resume_cancel():
    from ..boot import resume
    had = resume.cancel()
    return "[ok] 已清除中断标记，重启后不会自动续接。" if had \
        else "[*] 本来就没有待续接任务。"


def _service_listening() -> bool:
    """当前是否「服务端模式」：本机服务端口有没有在接连接。

    [2026-10-03 新增] 这套自重启机制的前提就是「有进程监听服务端口」——
    launcher.bat 的第一步正是 `netstat | findstr :PORT | findstr LISTENING`
    再 taskkill。没有监听 = 当前是前台 CLI：launcher 杀不到东西，却会
    照旧拉起 server.app，纯制造副作用。用它当模式判据。
    """
    try:
        from ..platforms import get_platform_adapter
        port = int(get_platform_adapter().get_port())
    except Exception:
        return False
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.6)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception as _e:
            _qnote(_e, "tools/resume_tools.py:70")


@tool("restart_safely",
      "安全重启 xlly 服务：脱离当前进程组执行重启脚本，"
      "重启后会自动接续当前被打断的任务（不要再用 pkill -f xlly）")
def restart_safely():
    """安全重启 xlly 服务（跨平台）。

    [2026-10-02 重写] 关键顺序问题：必须**先投递成功、再挂标记**。
    原来的顺序是先 request_reconnect()（会在 STATE 里挂「本轮要重启」），
    再投递脚本。Windows 上投递必然失败（没有 setsid/bash），而标记已经
    挂上——回合边界就会一直等新服务重连，用户看到的现象是「发不了对话」。

    [2026-10-02 W1] 投递动作整体移交平台适配层：本函数不再出现
    `if os.name == "nt"` 或 bash/cmd 字面量，也不再自己拼重启命令。
    平台差异（bash -lc / cmd /c / setsid / start /min）全部收口在
    xlly_harness/platforms/ 里，这里只描述「做什么」，不描述「在哪个系统怎么做」。
    """
    import os

    # 0) 模式闸门：这套重启只对「服务端模式」成立。
    # [2026-10-03 fix] 实测在 CLI（前台交互）模式下调用本工具，launcher.bat
    # 因为「没有进程监听服务端口」而杀不到任何东西，却照旧启动
    # xlly_harness.server.app —— 后台凭空多出一个空转的 web 后端，
    # 用户的 CLI 进程一点没动，表现为「重启后连不上、CLI 没反应」。
    # 自重启在 CLI 模式下不是坏了，是从来没有这条路径。这里直接拒绝，
    # 一个副作用也不制造。
    if not _service_listening():
        return (
            "[!!] 当前不是服务端模式（本机没有监听服务端口），自重启不适用。\n"
            "原因：重启 launcher 只做两件事——杀掉占用服务端口的进程、启动 "
            "xlly_harness.server.app。CLI 模式下它杀不到东西，却会凭空拉起一个"
            " web 后端，而你的终端进程不会被重启。\n"
            "正确做法：完全退出当前程序，重新运行 启动-Windows.bat。\n"
            "（本次没有投递任何重启，进程状态未改变）"
        )

    # 1) 先把当前任务进度刷盘（尽力而为，失败不影响重启）
    try:
        from ..boot import journal as _j
        _j.flush()
    except Exception as _e:
        _qnote(_e, "tools/resume_tools.py:113")

    # 2) 投递重启 —— 这一步不成功，后面一个标记都不许挂
    try:
        from ..platforms import get_platform_adapter, UnsupportedPlatformError
        adapter = get_platform_adapter()
    except UnsupportedPlatformError as e:
        return (f"[错误] {e}\n"
                "（未挂任何重启标记，本轮可正常继续）")
    except Exception as e:
        return (f"[错误] 平台适配层不可用：{type(e).__name__}: {e}\n"
                "（未挂任何重启标记，本轮可正常继续）")

    try:
        ok, out = adapter.spawn_restart()
    except Exception as e:
        return (f"[错误] 投递安全重启失败：{type(e).__name__}: {e}\n"
                "（未挂任何重启标记，本轮可正常继续；可手动重启 XLLY 后重试）")

    if not ok:
        return (f"[错误] 投递安全重启失败：{out}\n"
                "（未挂任何重启标记，本轮可正常继续；可手动重启 XLLY 后重试）")

    # 3) 投递成功，现在才挂标记
    try:
        from ..boot import resume as _rs
        _rs.request_reconnect()
        _rs.spawn_retry_watchdog()
    except Exception as _e:
        _qnote(_e, "tools/resume_tools.py:142")

    # 4) 写 restart.pending（客户端据此放宽重连窗口）
    try:
        import time as _time
        from .. import config as _cfg
        _p = os.path.join(_cfg.ROOT_DIR, "restart.pending")
        with open(_p, "w", encoding="utf-8") as _f:
            _f.write(str(_time.time()))
    except Exception as _e:
        _qnote(_e, "tools/resume_tools.py:152")

    return (f"[ok] {out}\n"
            "本轮任务已写入 running_turn.json，新服务启动后会自动续接；\n"
            f"重启日志：{os.path.join(adapter.get_root_path(), 'logs', 'restart.log')}")

