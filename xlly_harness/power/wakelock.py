"""按需 wakelock：引用计数，只在有任务时持有。"""

import subprocess
import shutil
import threading
from .. import logger

_lock = threading.Lock()
_count = 0
_held = False


def _have():
    return shutil.which("termux-wake-lock") is not None


def _do_lock():
    global _held
    if _held or not _have():
        return
    try:
        subprocess.run(["termux-wake-lock"], check=False, timeout=3,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _held = True
        logger.info("wakelock 已持有", tag="power")
    except Exception as e:
        logger.warn(f"wakelock 失败：{e}", tag="power")


def _do_unlock():
    global _held
    if not _held:
        return
    if not shutil.which("termux-wake-unlock"):
        return
    try:
        subprocess.run(["termux-wake-unlock"], check=False, timeout=3,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _held = False
        logger.info("wakelock 已释放", tag="power")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "power/wakelock:40")


def acquire(reason=""):
    global _count
    with _lock:
        _count += 1
        if _count == 1:
            _do_lock()
            logger.info(f"wakelock +1 -> 1（{reason}）", tag="power")


def release(reason=""):
    global _count
    with _lock:
        if _count <= 0:
            _count = 0
            return
        _count -= 1
        if _count == 0:
            _do_unlock()
            logger.info(f"wakelock -1 -> 0（{reason}）", tag="power")


def force_release():
    """紧急释放（进程退出等）。"""
    global _count, _resident
    with _lock:
        _count = 0
        _resident = False
        _do_unlock()


# ── 常驻模式 ──────────────────────────────────────────────
# [2026-10-02 新增] 原来的按需模式有个致命缺口：空闲时引用计数归零，
# 唤醒锁被释放，而 Android 的 doze 会把没锁的 Termux 进程冻结再回收
# ——这就是守护进程「自己嗝屁」的机制。常驻模式让 daemon 存活期间
# 始终持锁，空闲也不放。
_resident = False


def hold_resident(reason="daemon"):
    """常驻持有唤醒锁，空闲也不释放。daemon 启动时调一次即可。"""
    global _resident
    with _lock:
        _resident = True
        _do_lock()
        logger.info(f"wakelock 常驻模式开启（{reason}）", tag="power")
    return _held


def is_resident():
    return _resident


def status():
    return {"count": _count, "held": _held, "resident": _resident}
