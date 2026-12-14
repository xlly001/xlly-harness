"""电源 / 会话控制：锁屏、睡眠、关机、重启、注销。

[2026-10-02 新增] 桌面端的机器电源操作，与 sysinfo / proc 同属 host 层。
零第三方依赖，取不到就返回明确的「平台不支持」，不抛异常给上层。

  Windows  shutdown.exe /s|/r|/l 分派关机重启注销
           rundll32 powrprof.dll,SetSuspendState 睡眠
           ctypes.windll.user32.LockWorkStation 锁屏
  Linux    systemctl poweroff/reboot/suspend 电源与睡眠
           loginctl lock-session / terminate-user 锁屏与注销
           xdg-screensaver lock 锁屏兜底

安全约定：破坏性操作（关机 / 重启 / 注销）默认只做 dry-run，把「将执行的
命令」原样返回；必须显式传 force=True 且 confirm=True（二次确认）才真执行。
锁屏 / 睡眠同样默认 dry-run，force=True 才动手。
"""
from __future__ import annotations

import os
import subprocess

from . import power_cmd, probe
from ...quiet import note as _qnote

TIMEOUT = 15

# 会丢失未保存工作、影响整机或会话的操作，额外需要 confirm=True
DESTRUCTIVE = {"shutdown", "restart", "logout"}


def _run(cmd, timeout=TIMEOUT):
    """跑命令，返回 (returncode, stdout+stderr)。超时/异常不抛。"""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        return 127, "命令不存在：%s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "超时（%ss）：%s" % (timeout, " ".join(cmd))
    except Exception as e:
        return 1, "%s: %s" % (type(e).__name__, e)


def _unsupported(action):
    return "[!!] 平台不支持：%s 在当前系统（%s）上未实现。" % (
        action, probe.osid())


def _gate(action, cmd, force=False, dry_run=None, confirm=False):
    """统一安全闸门。返回 (是否放行, 提示文本)。

    - 默认 dry_run=True / 未传 force：只回显将执行的命令，不动手。
    - force=True 才真执行；破坏性操作还须 confirm=True（二次确认）。
    """
    if dry_run is None:
        dry_run = not force
    if not force:
        return False, ("[dry-run] %s 将执行：%s  —— 未传 force=True，不实际执行"
                       % (action, cmd))
    if dry_run:
        return False, ("[dry-run] %s 将执行：%s  —— 显式 dry_run=True"
                       % (action, cmd))
    if action in DESTRUCTIVE and not confirm:
        return False, ("[已拦截] %s 属于破坏性操作，需二次确认："
                       "请同时传 force=True 与 confirm=True。命令：%s"
                       % (action, cmd))
    return True, ""


def _done(rc, out, action):
    out = (out or "").strip()
    if rc == 0:
        return "[ok] %s 已执行。%s" % (action, out)
    return "[!!] %s 执行失败（rc=%s）：%s" % (action, rc, out)


def lock_screen(force=False, dry_run=None):
    """锁屏。Windows 走 ctypes/rundll32，Linux 走 loginctl/xdg-screensaver。"""
    oid = probe.osid()
    if oid == probe.WIN:
        cmd = "ctypes.windll.user32.LockWorkStation()"
        ok, msg = _gate("lock_screen", cmd, force, dry_run)
        if not ok:
            return msg
        try:
            import ctypes
            if ctypes.windll.user32.LockWorkStation():
                return "[ok] 锁屏已执行。"
        except Exception as _e:
            _qnote(_e, "capabilities/host/power.py:89")
        rc, out = _run(["rundll32.exe", "user32.dll,LockWorkStation"])
        return _done(rc, out, "锁屏")

    if oid == probe.LINUX:
        first = None
        for cmd in (["loginctl", "lock-session"], ["xdg-screensaver", "lock"]):
            ok, msg = _gate("lock_screen", " ".join(cmd), force, dry_run)
            if not ok:
                return msg
            rc, out = _run(cmd)
            if rc == 0:
                return "[ok] 锁屏已执行（%s）。" % cmd[0]
            first = first or out
        return "[!!] 锁屏失败：loginctl / xdg-screensaver 均不可用。%s" % (
            first or "")

    return _unsupported("lock_screen")


def sleep(force=False, dry_run=None, confirm=False):
    """进入睡眠 / 挂起。"""
    oid = probe.osid()
    if oid == probe.WIN:
        cmd = "rundll32.exe powrprof.dll,SetSuspendState 0,1,0"
        ok, msg = _gate("sleep", cmd, force, dry_run, confirm)
        if not ok:
            return msg
        return _done(*_run(["rundll32.exe", "powrprof.dll,SetSuspendState",
                            "0", "1", "0"]), "睡眠")

    if oid == probe.LINUX:
        cmd = "systemctl suspend"
        ok, msg = _gate("sleep", cmd, force, dry_run, confirm)
        if not ok:
            return msg
        rc, out = _run(["systemctl", "suspend"])
        if rc != 0:
            rc, out = _run(["loginctl", "suspend"])
        return _done(rc, out, "睡眠")

    return _unsupported("sleep")


def _dispatch(action, label, delay=0, force=False, dry_run=None,
              confirm=False, *, oid=None, runner=None, gate=None):
    """关机 / 重启的统一执行器：映射(纯函数) -> 闸门 -> 执行或回显。

    argv 只在 power_cmd.command_argv 里生成一次，dry-run 与实跑共用同一条
    路径，唯一区别是最后一步走 runner 还是只打印。oid / runner / gate 都是
    注入点，单测传假实现即可验证，不触碰真实系统。
    """
    oid = probe.osid() if oid is None else oid
    runner = _run if runner is None else runner
    gate = _gate if gate is None else gate
    argv = power_cmd.command_argv(action, oid, delay, force)
    if argv is None:
        return _unsupported(action)
    ok, msg = gate(action, power_cmd.format_argv(argv), force, dry_run, confirm)
    if not ok:
        return msg
    return _done(*runner(argv), label)


def shutdown(delay=0, force=False, dry_run=None, confirm=False, *,
             oid=None, runner=None, gate=None):
    """关机。破坏性：默认 dry-run，须 force=True 且 confirm=True 才执行。"""
    return _dispatch("shutdown", "关机", delay, force, dry_run, confirm,
                     oid=oid, runner=runner, gate=gate)


def restart(delay=0, force=False, dry_run=None, confirm=False, *,
            oid=None, runner=None, gate=None):
    """重启。破坏性：默认 dry-run，须 force=True 且 confirm=True 才执行。"""
    return _dispatch("restart", "重启", delay, force, dry_run, confirm,
                     oid=oid, runner=runner, gate=gate)



def logout(force=False, dry_run=None, confirm=False):
    """注销当前用户 / 结束会话。破坏性：须 force=True 且 confirm=True。"""
    oid = probe.osid()
    if oid == probe.WIN:
        cmd = "shutdown.exe /l"
        ok, msg = _gate("logout", cmd, force, dry_run, confirm)
        if not ok:
            return msg
        return _done(*_run(["shutdown.exe", "/l"]), "注销")
    if oid == probe.LINUX:
        user = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
        cmd = "loginctl terminate-user %s" % (user or "$USER")
        ok, msg = _gate("logout", cmd, force, dry_run, confirm)
        if not ok:
            return msg
        if user:
            return _done(*_run(["loginctl", "terminate-user", user]), "注销")
        return _done(*_run(["systemctl", "exit"]), "注销")
    return _unsupported("logout")


def capabilities():
    """当前平台支持哪些电源操作。"""
    oid = probe.osid()
    if oid in (probe.WIN, probe.LINUX):
        return {"platform": oid,
                "actions": ["lock_screen", "sleep", "shutdown",
                            "restart", "logout"],
                "destructive": sorted(DESTRUCTIVE)}
    return {"platform": oid, "actions": [],
            "note": "平台不支持（仅 Windows / Linux 实现）"}
