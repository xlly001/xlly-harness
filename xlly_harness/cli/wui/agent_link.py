"""agent_link.py：wui 与真实 agent 的连接层。

职责（对应「真实功能」要求）：
  1. 确保后端在跑——复用 repl.py 的拉起策略（subprocess 起 server 模块 + 轮询就绪）
  2. 暴露 XllyClient（与 repl.py / Web 前端同一条数据通路，不重复实现协议）
  3. 任务清单 / 状态的读取封装

零依赖：client.api 本身就是标准库 urllib 实现。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from ...quiet import note as _qnote


def backend_base() -> str:
    return os.environ.get("XLLY_SERVER", "http://127.0.0.1:8765")


def ensure_backend(timeout: float = 10.0, log=None):
    """确保 agent 后端可用。返回 XllyClient 或抛 RuntimeError。

    log：可选的回调（str -> None），wui 用来把过程写进主区。
    """
    from ...client.api import XllyClient, is_server_running

    def _say(msg):
        if log:
            log(msg)

    base = backend_base()
    if is_server_running(base):
        _say("[ok] 后端已就绪 " + base)
        return XllyClient(base)

    _say("[..] 后端未运行，正在拉起")
    try:
        # stderr 落盘而非 DEVNULL：后端起不来时能直接看到 traceback
        #（曾因吞掉 stderr 导致「启动超时」却查不到原因）
        import tempfile
        err_path = os.path.join(tempfile.gettempdir(), "xlly_backend_err.log")
        err_f = open(err_path, "w", encoding="utf-8")
        # PYTHONPATH 显式注入仓库根：不依赖 `-m` 的 cwd 解析语义
        #（实测 PyManager 的 python shim 在某些调用链下 cwd 不生效）
        env = os.environ.copy()
        prev = env.get("PYTHONPATH", "")
        root = repo_root()
        env["PYTHONPATH"] = root + (os.pathsep + prev if prev else "")
        # 诊断头：spawn 时的关键上下文（定位链路环境差异用）
        err_f.write(f"[spawn] repo_root={root}\n[spawn] cwd={os.getcwd()}\n"
                    f"[spawn] exe={sys.executable}\n[spawn] file={__file__}\n")
        err_f.flush()
        subprocess.Popen(
            [sys.executable, "-m", "xlly_harness.server.app"],
            stdout=subprocess.DEVNULL, stderr=err_f,
            start_new_session=True,
            cwd=root, env=env)
        _say(f"[..] 后端 stderr -> {err_path}")
        # [2026-10-18 修·句柄泄漏] 子进程已 dup stderr；父进程不关会泄漏 fd，
        # 且旧句柄一直锁着 xlly_backend_err.log（下次 spawn 覆盖写时行为依赖平台）。
        try:
            err_f.close()
        except Exception as _e_close:                            # noqa: BLE001
            _qnote(_e_close, "cli/wui/agent_link.py:close-err")
    except Exception as e:
        raise RuntimeError(f"拉起后端失败: {e}")

    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(0.3)
        if is_server_running(base):
            _say("[ok] 后端已就绪 " + base)
            return XllyClient(base)
    raise RuntimeError("后端启动超时（10s）")


def repo_root() -> str:
    """agent 仓库根（xlly_harness/ 的上一级），作为后端子进程的 cwd。

    本文件位于 <根>/xlly_harness/cli/wui/agent_link.py —— 从文件目录上溯 3 层
    （wui -> cli -> xlly_harness -> 根）。
    （曾经算成包目录 xlly_harness/ 本身，导致后端 -m 找不到模块）
    """
    here = os.path.dirname(os.path.abspath(__file__))   # ...\xlly_harness\cli\wui
    return os.path.dirname(os.path.dirname(os.path.dirname(here)))  # -> 仓库根


def fetch_tasks(client):
    """拉任务清单。返回 (items, summary)；失败返回 ([], '')。

    /v1/tasks -> {"tasks": [...], "summary": str, "session": str}
    tasks 条目结构不做强假设，渲染层按 dict 取字段、按 str 兜底。
    """
    try:
        r = client.tasks()
        if isinstance(r, dict):
            return (r.get("tasks") or [], r.get("summary") or "")
    except Exception as _e:
        _qnote(_e, "cli/wui/agent_link.py:94")
    return ([], "")


def fetch_status(client):
    """拉 /v1/status 的关键帧：模型 / 会话 / 工具数。失败返回占位。"""
    out = {"model": "-", "session": "-", "tools": "-", "ws": "-"}
    try:
        st = client.status() or {}
        out["model"] = st.get("model") or "-"
        sess = st.get("session") or {}
        if isinstance(sess, dict):
            out["session"] = sess.get("name") or sess.get("session") or "-"
        elif isinstance(sess, str):
            out["session"] = sess
        tools = st.get("tools")
        if isinstance(tools, dict):
            out["tools"] = tools.get("count", "-")
        elif isinstance(tools, (int, float)):
            out["tools"] = int(tools)
        ws = st.get("workspace")
        if isinstance(ws, dict):
            out["ws"] = ws.get("name") or "-"
    except Exception as _e:
        _qnote(_e, "cli/wui/agent_link.py:118")
    return out


def task_line(t) -> str:
    """把一条任务渲染成一行（结构不做强假设）。"""
    if isinstance(t, str):
        return t
    if isinstance(t, dict):
        mark = "[x]" if str(t.get("status", "")).lower() in ("done", "completed", "ok") else "[ ]"
        text = t.get("text") or t.get("content") or t.get("title") or t.get("id") or "?"
        return f"{mark} {text}"
    return str(t)