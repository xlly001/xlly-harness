"""上下文隔离：保证每一个对话都是独立、干净的上下文。

背景与目标
----------
TUI 里说「新对话」应该得到一个全新的上下文：不带上一个对话的消息、
不带它的系统提示残留。本项目里“对话”= 工作区下的一份会话文件
（storage/sessions.py），消息历史天然分文件存放；本模块把这些能力
收拢成单一入口，并补上此前缺失的保证：

1. new_context()  —— 原子化开启全新对话：
   - 自动去重命名（绝不覆盖同名旧对话的历史）；
   - 空历史起步；切换为当前对话（SERVER 端 STATE + 持久化）。
2. status()       —— 报告某对话的隔离状态：消息数 / 是否全新 / 文件位置。
3. turn_scope()   —— 回合级上下文绑定信息解析（供 server 侧使用）：
   一个回合从开始到结束只认自己的 workspace+session，中途用户
   新建/切换对话也不会把本轮历史写进别的对话文件。

设计约束
- 本模块不做 IO 之外的事情；所有读写走 storage.sessions，保证单一事实源。
- 默认名用 chat-MMDD-HHMM；重名自动追加 -2/-3…（绝不覆盖）。
"""
import re
import time

from .state import STATE
from .storage import sessions


def _clean_name(name):
    """清洗用户给的对话名：去路径分隔符与空白，限长 40。"""
    name = re.sub(r"[\\/:*?\"<>|\s]+", "-", str(name or "")).strip("-")
    return name[:40]


def _unique_name(ws, base):
    """避免与现有对话重名：重名追加 -2/-3…（绝不覆盖旧历史）。"""
    existing = set(sessions.list_sessions(ws))
    if base not in existing:
        return base
    i = 2
    while f"{base}-{i}" in existing:
        i += 1
    return f"{base}-{i}"


def new_context(name=None, workspace=None):
    """开启一个全新的隔离对话（空上下文），并切换为当前。

    参数：
        name      —— 对话名（可空，默认 chat-MMDD-HHMM）
        workspace —— 工作区（可空，默认当前）

    返回：
        {"ok": True, "workspace", "session", "renamed": 是否因重名加了后缀}
    """
    ws = workspace or STATE.get("workspace", "default")
    base = _clean_name(name) or time.strftime("chat-%m%d-%H%M")
    sn = _unique_name(ws, base)
    # create_session 会写入空历史并设为该工作区当前对话
    sessions.create_session(ws, sn)
    if ws == STATE.get("workspace", "default"):
        STATE["session"] = sn
    return {"ok": True, "workspace": ws, "session": sn,
            "renamed": sn != base}


def status(workspace=None, session=None):
    """报告一个对话的隔离状态。

    返回：
        workspace / session / exists / messages（非 system 条数）
        fresh（是否全新上下文）/ path（文件位置）
    """
    ws = workspace or STATE.get("workspace", "default")
    sn = session or STATE.get("session", "main")
    h = sessions.load(workspace=ws, session=sn)
    msgs = [m for m in (h or []) if m.get("role") != "system"]
    try:
        path = sessions._path(ws, sn)
    except Exception:
        path = ""
    return {
        "workspace": ws,
        "session": sn,
        "exists": h is not None,
        "messages": len(msgs),
        "fresh": len(msgs) == 0,
        "path": path,
    }


def turn_scope(turn):
    """解析一个回合的上下文归属（workspace, session）。

    供 server 侧在回合开始/保存时显式使用，避免依赖全局 STATE。
    """
    ws = getattr(turn, "workspace", None) or STATE.get("workspace", "default")
    sn = getattr(turn, "session", None) or STATE.get("session", "main")
    return ws, sn
