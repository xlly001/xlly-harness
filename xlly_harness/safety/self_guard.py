"""自杀保护：拦住会把 xlly 自己杀掉的命令。

事故复盘
--------
agent 想重启服务，执行了：

    pkill -9 -f xlly-daemon; sleep 2

但 agent 自己就跑在 xlly 的 server 进程里（cmdline 含
`xlly_harness.server.app`，与 daemon 同属一个进程树），这一刀下去
连自己一起杀了 —— 回合断在半路，重启后没人知道刚才在干嘛。

为什么不是「禁止 pkill」
----------------------
重启服务本身是合理需求，问题出在「在进程内原地自杀」。所以这里的做法
不是封杀，而是改写：把「就地 pkill」换成「脱离进程组的安全重启」——
重启由平台适配层投递成一个独立进程（POSIX 走 setsid/nohup，Windows 走
独立新进程），即便当前进程被杀，它也能继续把服务拉起来；新服务启动后靠
boot/journal + boot/resume 自动接续被中断的任务。

判定为「自杀」的几种情况：
- pkill / killall 的目标模式命中 xlly 自身进程名；
- kill 的目标 pid 等于自己（或自己的父进程）；
- fuser -k 打在 xlly 端口上；
- kill -9 -1 / killall5 这类「杀全部」。
"""
import os
import re
import subprocess
from ..quiet import note as _qnote

# xlly 自身的进程名特征（出现在 cmdline 里就可能是自己人）
_SELF_NAMES = (
    "xlly-daemon",
    "xlly-server",
    "xlly_harness.server.app",
    "xlly_harness.cli",
    "xlly-harness",
)

# [2026-10-04] Windows 上跑 xlly 的进程映像名就是 python.exe，
# cmdline 特征（xlly-daemon 等）在 tasklist 里看不到。宁可多拦一次，
# 也不要漏掉「agent 把正在跑 xlly 的 python 杀掉」这种事故。
if os.name == "nt":
    _SELF_NAMES = _SELF_NAMES + ("python.exe", "pythonw.exe")

# pkill / killall / kill 系列
# [2026-10-04 fix] 补 Windows：taskkill / Stop-Process 一样能杀掉自己，
# 原来只认 pkill|killall|kill —— Windows 上整条自杀保护都挂不上。
_KILL_CMD = re.compile(
    r"(?:^|[;&|]\s*|\bsudo\s+)(pkill|killall|kill|taskkill|stop-process)\b",
    re.IGNORECASE)
_ALL_KILL = re.compile(
    r"\bkill(?:all5)?\s+(?:-[\w-]+\s+)*-1\b"
    r"|\btaskkill\b[^;&|]*/im\s+(?:python\w*\.exe|\*)\b",
    re.IGNORECASE)
_FUSER = re.compile(r"\bfuser\s+-k\b")
def _port() -> str:
    """服务端口：问适配层（单一事实源），取不到回落 8765。[W2]"""
    try:
        from ..platforms import get_platform_adapter
        return str(get_platform_adapter().get_port())
    except Exception:
        return "8765"


_PORT = "8765"  # [W2 已废弃] 仅兼容外部引用；判定逻辑请用 _port()

# 安全重启脚本（按平台给出）

# 安全重启命令：整体移交平台适配层（xlly_harness/platforms/）。
#
# [2026-10-02 W1] 这里曾经有两条平台命令字面量，也都出过事故：
#   _POSIX_SAFE_RESTART = "setsid nohup bash ~/xlly-harness/restart_server.sh ..."
#       —— Windows 上没有 setsid/nohup/bash，必然 WinError 2；
#   _WIN_SAFE_RESTART   = 'start "" /min cmd /c xlly.bat'
#       —— xlly.bat 是**交互菜单**，会卡在 `choice` 等输入，等于没重启。
# 现在本模块不再出现任何平台命令字面量，一律问适配层要。
#
# 取不到适配器时返回的兜底命令：只打印提示，不做任何危险动作。
# **绝不**回落成 POSIX 字面量——那会在 Windows 上反复失败（本次重构的动因）。
_NO_ADAPTER_MSG = (
    'echo "[!!] 当前系统没有对应的平台适配器，已拒绝执行重启命令；'
    '请手动重启 XLLY。"'
)


def safe_restart_cmd() -> str:
    """当前平台的安全重启命令（由适配层生成）。"""
    try:
        from ..platforms import get_platform_adapter
        return get_platform_adapter().get_restart_cmd()
    except Exception:
        return _NO_ADAPTER_MSG


def __getattr__(name):
    """兼容旧引用：SAFE_RESTART 改为按需计算的历史常量。

    live 代码已无引用（仅 ops/ 下一次性补丁脚本还提到它），保留这个入口
    是为了外部插件/旧脚本 `from ...self_guard import SAFE_RESTART` 时
    不至于 AttributeError。新代码请直接用 safe_restart_cmd()。
    """
    if name == "SAFE_RESTART":
        return safe_restart_cmd()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _self_pids():
    """可能属于 xlly 自己的 pid 集合（自己 + 父进程）。"""
    pids = {os.getpid()}
    try:
        pids.add(os.getppid())
    except Exception as _e:
        # 拿不到父 pid 不影响判定：自己那条一定能拿到
        _qnote(_e, "safety/self_guard.py:113")
    return pids


def _cmdline(pid):
    # [2026-10-04 fix] Windows 没有 /proc。退回 tasklist 取映像名——
    # 虽然拿不到完整命令行，但「这个 pid 是不是 python」足够判自杀了。
    if os.name == "nt":
        try:
            r = subprocess.run(
                ["tasklist", "/FI", "PID eq %d" % int(pid),
                 "/FO", "CSV", "/NH"],
                capture_output=True, timeout=5)
            return (r.stdout or b"").decode("utf-8", "ignore")
        except Exception:
            return ""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return f.read().replace(b"\x00", b" ").decode("utf-8", "ignore")
    except Exception:
        return ""


def _analyze_raw(cmd):
    """检查一条 shell 命令是否会杀掉 xlly 自己（原始判定，不含「未完成工作」闸门）。

    返回 dict：
        hit     —— 是否命中自杀风险
        kind    —— "restart"（重启类，可安全改写）/ "kill"（纯自杀，建议直接拦）
        reason  —— 命中的原因，人话
        safe_cmd—— 命中时建议替换成的安全命令
    """
    s = str(cmd or "")
    if not s.strip():
        return {"hit": False, "kind": "", "reason": "", "safe_cmd": ""}

    # 1) 杀全部进程
    if _ALL_KILL.search(s):
        return {"hit": True, "kind": "kill",
                "reason": "kill -1 / killall5 会杀掉系统里的全部进程",
                "safe_cmd": safe_restart_cmd()}

    # 2) pkill / killall / kill 指向 xlly 自身
    m = _KILL_CMD.search(s)
    if m:
        low = s.lower()
        for name in _SELF_NAMES:
            if name in low:
                return {"hit": True, "kind": "restart",
                        "reason": f"命中自身进程名「{name}」，会杀掉正在跑的 xlly",
                        "safe_cmd": safe_restart_cmd()}
        # kill 自身 pid
        for pid in _self_pids():
            if re.search(r"kill\b[^;&|]*\b%d\b" % pid, s):
                return {"hit": True, "kind": "kill",
                        "reason": f"目标是当前进程自身（pid {pid}）",
                        "safe_cmd": safe_restart_cmd()}
        # kill 一个 cmdline 里带 xlly 的 pid（动态判定）
        for tok in re.findall(r"\b\d{2,7}\b", s):
            cl = _cmdline(tok)
            if cl and any(n in cl for n in _SELF_NAMES):
                return {"hit": True, "kind": "restart",
                        "reason": f"目标 pid {tok} 是 xlly 进程（{cl.strip()[:60]}）",
                        "safe_cmd": safe_restart_cmd()}

    # 3) fuser -k 打在服务端口上
    if _FUSER.search(s) and _port() in s:
        return {"hit": True, "kind": "restart",
                "reason": f"fuser -k 会释放 xlly 服务端口 {_port()}（即杀掉服务）",
                "safe_cmd": safe_restart_cmd()}

    # 4) 裸 pgrep + kill 组合里带 xlly 关键字（如 kill $(pgrep -f xlly)）
    if "pgrep" in s.lower() and "kill" in s.lower():
        low = s.lower()
        if any(n in low for n in _SELF_NAMES):
            return {"hit": True, "kind": "restart",
                    "reason": "pgrep 模糊匹配 xlly 后 kill，会连自己一起杀",
                    "safe_cmd": safe_restart_cmd()}

    return {"hit": False, "kind": "", "reason": "", "safe_cmd": ""}


def rewrite(cmd):
    """把危险命令替换成安全命令。没命中就原样返回。"""
    a = analyze(cmd)
    if a["hit"] and a["safe_cmd"]:
        return a["safe_cmd"], a
    return cmd, a


# ── 「未完成工作」闸门（2026-09-30）─────────────────────────
# 需求：杀死自己之前，如果还有没做完的活，就不能直接结束——要先等新服务
# 重连，接上了再继续。所以命中自杀风险时再问一句：这一轮干完了吗？
#
# 判定顺序（任一为真就算「没干完」）：
#   1. 本轮已经挂过重启标记（说明重置已经在路上，现在还停在这儿=没干完）；
#   2. 回合日志还在 running 状态（这一轮还没收尾）。
_DEFER_CMD = ("echo '[xlly] 本轮任务尚未完成：已拦下会终止自己的操作，"
              "正在等待服务重连后自动续接'")


def pending_resume_marker():
    """这一轮有没有没干完的活。有就返回原因，没有返回空串。"""
    try:
        from ..state import STATE
        if STATE.get("_pending_resume"):
            return "本轮已安排重启，却在重启前就停了"
    except Exception as _e:
        # 只是拿不到内存标记，继续看落盘状态，不影响判定
        _qnote(_e, "safety/self_guard.py:222")
    try:
        from ..boot import journal as _j
        d = _j.read()
        if d and d.get("status") == "running":
            return "本轮任务尚未收尾（回合日志仍在运行）"
    except Exception as _e:
        # 读不到日志就当「没有未完成工作」：宁可放过，不要把正常命令堵死
        _qnote(_e, "safety/self_guard.py:230")
    return ""


def analyze(cmd):
    """最终判定：会自杀的命令 + 还有未完成工作 -> 改成「等待重连」。

    返回 dict：hit / kind / reason / safe_cmd
    kind 取值：
      restart —— 会杀到自己的重启类命令，可安全改写
      kill   —— 纯自杀，建议直接拦
      defer  —— 有未完成工作，既不杀也不重启，先停住等重连
    """
    res = _analyze_raw(cmd)
    if not res.get("hit"):
        return res
    why = pending_resume_marker()
    if why:
        return {
            "hit": True,
            "kind": "defer",
            "reason": f"{res['reason']}；且{why}",
            "safe_cmd": _DEFER_CMD,
        }
    return res
