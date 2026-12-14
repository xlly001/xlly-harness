"""快捷命令：静默跑 agent，只返回最后结果。"""

import io
import contextlib
import threading
import time
from datetime import datetime
from ..state import STATE
from ..storage import sessions, memory
from ..i18n import t as _ti18n


_QUICK_PRESETS = None
_PRESETS_LOCK = threading.Lock()


def _presets_path():
    import os
    from .. import config
    return os.path.join(config.ROOT_DIR, "quick_commands.json")


def _load_presets():
    global _QUICK_PRESETS
    with _PRESETS_LOCK:
        if _QUICK_PRESETS is not None:
            return _QUICK_PRESETS
        import os, json
        p = _presets_path()
        defaults = [
            {"id": "battery", "label": _ti18n("quick.preset.battery.label"),
             "text": _ti18n("quick.preset.battery.text")},
            {"id": "status", "label": _ti18n("quick.preset.status.label"),
             "text": _ti18n("quick.preset.status.text")},
            {"id": "summarize_sms",
             "label": _ti18n("quick.preset.summarize_sms.label"),
             "text": _ti18n("quick.preset.summarize_sms.text")},
            {"id": "notify_test",
             "label": _ti18n("quick.preset.notify_test.label"),
             "text": _ti18n("quick.preset.notify_test.text")},
            {"id": "time", "label": _ti18n("quick.preset.time.label"),
             "text": _ti18n("quick.preset.time.text")},
        ]
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    _QUICK_PRESETS = json.load(f)
                    return _QUICK_PRESETS
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "server/routes_quick:45")
        _QUICK_PRESETS = defaults
        try:
            from ..utils.io import save_json
            save_json(p, defaults, backup=False)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "server/routes_quick:51")
        return _QUICK_PRESETS


def _save_presets(items):
    global _QUICK_PRESETS
    import json
    _QUICK_PRESETS = items
    try:
        from ..utils.io import save_json
        save_json(_presets_path(), items, backup=False)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "server/routes_quick:63")


def list_presets():
    return {"presets": _load_presets()}


def add_preset(payload):
    from .routes_admin import _as_str
    # [2026-10-14 修·审计发现] label/text 裸 .strip()：传非字符串会断连接。
    label = _as_str(payload.get("label")).strip()
    text = _as_str(payload.get("text")).strip()
    if not label or not text:
        return {"error": _ti18n("quick.err.label_text_required")}, 400
    import uuid
    items = list(_load_presets())
    items.append({
        "id": uuid.uuid4().hex[:6],
        "label": label,
        "text": text,
    })
    _save_presets(items)
    return {"ok": True, "presets": items}


def remove_preset(payload):
    from .routes_admin import _as_str
    # [2026-10-14 修·审计发现] ① pid 未收敛；② `x["id"]` 遇缺键条目会 KeyError。
    pid = _as_str(payload.get("id")).strip()
    items = [x for x in _load_presets()
             if isinstance(x, dict) and x.get("id") != pid]
    _save_presets(items)
    return {"ok": True, "presets": items}


def run(payload):
    """同步跑一个快捷命令，只返回 final content。"""
    from .routes_admin import _as_str
    text = _as_str(payload.get("text")).strip()
    if not text:
        return {"error": _ti18n("api.err.required", field="text")}, 400

    session = payload.get("session") or STATE.get("session", "default")
    want_tts = bool(payload.get("tts", False))
    want_notify = bool(payload.get("notify", False))
    want_clipboard = bool(payload.get("clipboard", False))
    # [2026-10-01 fix] 同 queue_add：非数字直接 int() 会抛 ValueError
    # 断连接；取值本身非法时退回默认 120。
    from .routes_admin import _as_int
    timeout = _as_int(payload.get("timeout"), 120)
    if timeout is None or timeout <= 0:
        timeout = 120

    result_box = {"done": False, "content": "", "error": None}
    _ = threading.Event()

    from ..power import wakelock
    wakelock.acquire(f"quick-{session}")

    def _work():
        try:
            from ..agent.loop import run_agent
            from ..agent.prompt import build_system_prompt
            from ..tools import load_builtin

            memory.init()
            load_builtin()

            # 用独立会话，不污染主会话
            quick_session = f"quick-{session}"
            sessions.set_current(quick_session)
            history = sessions.load() or []
            if not history or history[0].get("role") != "system":
                history.insert(0, {
                    "role": "system",
                    "content": build_system_prompt(),
                })

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                result = run_agent(text, history, hook=None)
            sessions.save(history)

            # 恢复原会话
            sessions.set_current(session)

            result_box["content"] = result or ""
            result_box["done"] = True
        except Exception as e:
            result_box["error"] = str(e)
            result_box["done"] = True

    th = threading.Thread(target=_work, daemon=True)
    th.start()
    th.join(timeout=timeout)

    wakelock.release(f"quick-{session}")

    if not result_box["done"]:
        return {"error": _ti18n("quick.err.timeout", timeout=timeout)}

    content = result_box["content"] or ""
    err = result_box["error"]

    # 可选副作用
    if want_tts and content:
        try:
            import subprocess
            import shutil
            if shutil.which("termux-tts-speak"):
                subprocess.run(["termux-tts-speak", content[:300]],
                               check=False, timeout=20)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "server/routes_quick:165")

    if want_notify and content:
        try:
            import subprocess
            import shutil
            if shutil.which("termux-notification"):
                subprocess.run([
                    "termux-notification",
                    "--title", "XLLY",
                    "--content", content[:200],
                    "--id", "xlly-quick",
                ], check=False, timeout=5)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "server/routes_quick:179")

    if want_clipboard and content:
        try:
            import subprocess
            import shutil
            if shutil.which("termux-clipboard-set"):
                subprocess.run(["termux-clipboard-set", content],
                               check=False, timeout=5)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "server/routes_quick:189")

    return {
        "ok": True,
        "text": text,
        "content": content,
        "error": err,
        "session": session,
        "finished": datetime.now().isoformat(),
    }
