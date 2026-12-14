"""通知监听主循环。"""

import os
import json
import shutil
import subprocess
import threading
import time
from datetime import datetime
from . import classifier, store
from .. import config, logger

_running = False
_thread = None
_events = []   # 内存里最近事件，供 API 查询
_events_lock = threading.Lock()
_MAX_EVENTS = 200

INTERVAL = 20  # 秒


def _list_notifications():
    if not shutil.which("termux-notification-list"):
        return []
    try:
        r = subprocess.run(["termux-notification-list"],
                           capture_output=True, text=True,
                           timeout=8, stdin=subprocess.DEVNULL)
        data = json.loads(r.stdout or "[]")
        return data or []
    except Exception:
        return []


def _clip(text):
    if not shutil.which("termux-clipboard-set"):
        return
    try:
        subprocess.run(["termux-clipboard-set", text],
                       check=False, timeout=3,
                       stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "perception/notify_watch:42")


def _vibrate(ms=80):
    if not shutil.which("termux-vibrate"):
        return
    try:
        subprocess.run(["termux-vibrate", "-d", str(ms)],
                       check=False, timeout=3)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "perception/notify_watch:52")


def _toast(text):
    if not shutil.which("termux-toast"):
        return
    try:
        subprocess.run(["termux-toast", "-g", "middle", text[:80]],
                       check=False, timeout=3)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "perception/notify_watch:62")


def _tts(text):
    if not shutil.which("termux-tts-speak"):
        return
    try:
        subprocess.run(["termux-tts-speak", text[:200]],
                       check=False, timeout=15)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "perception/notify_watch:72")


def _record(kind, n, code=None):
    global _events
    ev = {
        "ts": datetime.now().isoformat(),
        "kind": kind,
        "pkg": n.get("packageName", ""),
        "title": n.get("title", ""),
        "content": (n.get("content") or "")[:200],
        "code": code,
    }
    with _events_lock:
        _events.append(ev)
        if len(_events) > _MAX_EVENTS:
            _events = _events[-_MAX_EVENTS:]


def _perception_cfg():
    """环境感知的细分开关（缺省全开，与历史行为一致）。

    [2026-10-26 用户反馈「设置是空壳」] `perception.auto_copy_code` /
    `auto_vibrate` 在 DEFAULTS 里登记了却**全仓零消费者**（2026-10-05 曾因此
    从设置界面摘掉）。这里补上读取点：验证码处理原来是无条件复制+震动，
    现在分别受这两个开关控制，才让它们从「死键」变成真开关。
    """
    try:
        p = (config.CFG or {}).get("perception")
        return p if isinstance(p, dict) else {}
    except Exception:                                        # noqa: BLE001
        return {}


def _handle_one(n):
    kind, code = classifier.classify(n)
    summary = classifier.summarize(n)
    pc = _perception_cfg()

    if kind == "verify_code" and code:
        # 验证码：按开关决定复制 / 震动 / toast（默认都开，保持原行为）
        if pc.get("auto_copy_code", True):
            _clip(code)
            _toast(f"验证码 {code} 已复制")
        else:
            _toast(f"验证码 {code}")
        if pc.get("auto_vibrate", True):
            _vibrate(100)
        _record("verify_code", n, code=code)
        logger.info(f"验证码 {code}（{n.get('packageName')}）",
                    tag="perception")
        return

    if kind == "important":
        _record("important", n)
        logger.info(f"重要通知：{summary}", tag="perception")
        return

    if kind == "spam":
        _record("spam", n)
        return

    # normal 不记录


def _tick():
    notifications = _list_notifications()
    for n in notifications:
        if not isinstance(n, dict):
            continue
        # 跳过自己的常驻通知
        if n.get("packageName", "") == "com.termux.api":
            continue
        if n.get("id") == "xlly-daemon":
            continue
        if not store.is_new(n):
            continue
        try:
            _handle_one(n)
        except Exception as e:
            logger.log(f"通知处理失败：{e}")


def _loop():
    # [2026-09-28] 移除冗余的 global _running（本函数只读取，不赋值）
    logger.info("通知监听启动", tag="perception")
    while _running:
        try:
            _tick()
        except Exception as e:
            logger.log(f"通知循环异常：{e}")
        time.sleep(INTERVAL)


def start():
    global _running, _thread
    if _running:
        return
    _running = True
    _thread = threading.Thread(target=_loop, daemon=True,
                               name="notify-watch")
    _thread.start()


def stop():
    global _running
    _running = False


def recent_events(limit=50):
    with _events_lock:
        return list(_events)[-limit:]


def is_running():
    return _running
