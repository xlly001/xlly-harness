"""任务完成通知：termux 通知/震动/日志。"""
import subprocess, shutil, os, time
import sys
from ...quiet import note as _qnote

def _have(c): return shutil.which(c) is not None

def termux_notify(title, content):
    if not _have("termux-notification"): return False
    try:
        subprocess.run(["termux-notification","--title",title,"--content",content],
                       timeout=3, capture_output=True)
        return True
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/tasks/notifier:12")
        return False

def termux_vibrate(ms=200):
    if not _have("termux-vibrate"): return False
    try:
        subprocess.run(["termux-vibrate","-d",str(ms)],timeout=2,capture_output=True)
        return True
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/tasks/notifier:19")
        return False

def log_to_file(name, content):
    try:
        try:
            from ... import config as _cfg
            root = _cfg.ROOT_DIR
        except Exception:
            root = os.path.expanduser("~/.xlly_harness")
        p = os.path.join(root, "logs", f"notify_{name}.log")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p,"a",encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] {content}\n")
        return True
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/tasks/notifier:28")
        return False

RULES = {
    "done":     ["termux","vibrate"],
    "failed":   ["termux","vibrate"],
    "timeout":  ["termux"],
    "retry":    ["log"],
}
_quiet = False
def set_quiet(on=True):
    global _quiet; _quiet = on
def is_quiet(): return _quiet

def notify_event(tid, kind, payload=None):
    if _quiet: return []
    chans = RULES.get(kind, [])
    out = []
    for c in chans:
        # [2026-11-07 修·恒成功] 旧实现每条通道写死 True，完全不看
        # termux_notify/termux_vibrate/log_to_file 的返回值——没有 termux 的
        # 机器上"振动"根本没发生，回执却说成功。
        ok = False
        try:
            if c == "termux":
                ok = termux_notify(f"任务 {kind}", f"{tid} {str(payload or '')[:100]}")
            elif c == "vibrate":
                ok = termux_vibrate(200)
            elif c == "log":
                ok = log_to_file(tid, f"{kind} {payload}")
        except Exception:
            _qnote(sys.exc_info()[1], "capabilities/tasks/notifier:54")
            ok = False
        out.append((c, bool(ok)))
    return out
