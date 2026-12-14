import os
import sys
import threading
from .quiet import note as _qnote

#: 护住 STATE["tokens"] 的读-改-写（track_usage 会被主循环 / 并行子 agent /
#: 服务端请求线程同时调用）。见 track_usage 的注释。
_USAGE_LOCK = threading.RLock()


def _initial_cwd():
    """取初始工作目录。

    进程 cwd 可能已经失效（项目目录被改名/删除后，老进程仍持有旧路径），
    此时 os.getcwd() 会抛 FileNotFoundError。回退到 HOME，
    否则 run_shell / run_shell_bg 等所有子进程都会启动失败。
    """
    try:
        c = os.getcwd()
        if c and os.path.isdir(c):
            return c
    except Exception:
        _qnote(sys.exc_info()[1], "state:15")
        pass
    return os.path.expanduser("~")


def _initial_workspace(default="default"):
    """上次打开的工作区（`workspaces.json` 的 `last` 字段）。

    [2026-10-31 用户要求] 「默认工作区是上一次打开的」。原实现把
    `STATE["workspace"]` 硬编码成 `"default"`，进程一重启就回到 default，
    用户每次都得手动切回去。这里读落盘的 `last`；工作区已被删掉、或文件
    读不出来（首次启动/盘只读）就回退 default，绝不让启动因此失败。
    """
    try:
        import json
        from . import config
        p = os.path.join(config.ROOT_DIR, "workspaces.json")
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        last = str(d.get("last") or "")
        if last and last in (d.get("workspaces") or {}):
            return last
    except Exception:
        _qnote(sys.exc_info()[1], "state:_initial_workspace")
    return default


STATE = {
    "cwd": _initial_cwd(),
    "power_save": False,
    "pager": True,
    "pager_lines": 25,
    "notify_on_done": True,
    "workspace": _initial_workspace(),
    "session": "main",
    "model": None,
    "vision_model": None,
    "tokens": {"prompt": 0, "completion": 0, "total": 0, "calls": 0},
}


def current_model():
    from . import config
    # [2026-09-29 fix] 配置里存的是正式名，发请求前转成接口 id，
    # 保证「明面显示」和「内置参数」同一个值，也不用改调用方。
    return config.to_api_model(STATE["model"] or config.MODEL)


def current_vision_model():
    from . import config
    return config.to_api_model(STATE["vision_model"] or config.VISION_MODEL)


def track_usage(p, c, t):
    """累加全局用量。

    [2026-10-13 修·审计发现] 原来是四句裸 `+=`：主循环、并行子 agent
    （ThreadPoolExecutor 里的 `orchestrator.run_one`，track=True）、服务端请求
    线程都会调它，而 `+=` 在 Python 里是"读-改-写"，多线程下会**丢更新**
    （少记 token）。主循环还拿这组数做"调用前后差值"当本次用量、
    标成 `usage_source="provider"` —— 丢更新会让熔断与账本一起失真。
    这里用一把进程内锁护住读-改-写（跨进程的账本收口在 goal_mode/ledger）。
    """
    with _USAGE_LOCK:
        STATE["tokens"]["prompt"] += p
        STATE["tokens"]["completion"] += c
        STATE["tokens"]["total"] += t
        STATE["tokens"]["calls"] += 1


def usage_snapshot():
    """读一份用量快照（锁内取），供"调用前后差值"这类口径使用。"""
    with _USAGE_LOCK:
        return dict(STATE["tokens"])
