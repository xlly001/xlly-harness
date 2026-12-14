"""模式状态持久化（current_mode_state.json）。

[2026-10-02 新增] 记录当前激活的模式组合、所处阶段、已执行步数。

结构：
  {
    "modes": ["plan","team","goal"],
    "phase": "planning|awaiting_approval|executing|done|paused",
    "goal": "……",
    "steps": 0,
    "awaiting_approval": false,
    "plan": "...",
    "updated": "...",
    "history": [...]
  }

对话/进程中断后，load_mode_state() 能把"我在哪个模式、走到哪"捞回来。
"""
from __future__ import annotations

import json
import os
import time
from ..quiet import note as _qnote

MODE_STATE_FILE = "current_mode_state.json"


def _root() -> str:
    try:
        from .. import config
        r = getattr(config, "ROOT_DIR", "")
        if r:
            return r
    except Exception as _e:
        _qnote(_e, "modes/state.py:34")
    return os.path.expanduser("~/.xlly_harness")


def _path() -> str:
    return os.path.join(_root(), MODE_STATE_FILE)


def _empty() -> dict:
    return {
        "modes": [],
        "phase": "idle",
        "goal": "",
        "steps": 0,
        "awaiting_approval": False,
        "plan": "",
        "updated": "",
        "history": [],
    }


def load_mode_state() -> dict:
    p = _path()
    if not os.path.exists(p):
        return _empty()
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        base = _empty()
        base.update(d if isinstance(d, dict) else {})
        return base
    except Exception:
        return _empty()


def load_mode_state_ex():
    """返回 (state, health)，health ∈ {"missing", "ok", "corrupt"}。

    [2026-10-09 新增·P0] 闸门必须能区分"文件不存在（正常空闲）"和"文件存在但读坏了"：
    前者应放行，后者必须 **fail-closed**。原来两者都返回 `_empty()`（modes=[]、
    awaiting_approval=False）→ 把 current_mode_state.json 写成非法 JSON 就能让
    计划模式的写拦截整体失效（安全评审给的复现场景）。
    """
    p = _path()
    if not os.path.exists(p):
        return _empty(), "missing"
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            return _empty(), "corrupt"
        base = _empty()
        base.update(d)
        return base, "ok"
    except Exception:
        return _empty(), "corrupt"


def save_mode_state(st: dict) -> dict:
    st = st if isinstance(st, dict) else _empty()
    st["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    hist = st.setdefault("history", [])
    if len(hist) > 100:
        st["history"] = hist[-100:]
    p = _path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
        # [2026-10-13 修·审计发现] 补 flush + fsync（原来只有 tmp + replace）：
        # 本机是 U 盘，掉电时 rename 可能先于数据落盘，得到"文件在、内容空"，
        # 模式运行态（续跑与叠加的依据）就此丢失。全仓原子写助手统一口径。
        f.flush()
        try:
            os.fsync(f.fileno())
        except Exception as _e_fsync:                            # noqa: BLE001
            _qnote(_e_fsync, "modes/state:save_mode_state:fsync")
    os.replace(tmp, p)
    return st


def reset_mode_state() -> dict:
    return save_mode_state(_empty())


def note(st: dict, text: str) -> dict:
    st.setdefault("history", []).append(
        {"t": time.strftime("%H:%M:%S"), "text": str(text)[:200]})
    return st
