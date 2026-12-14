"""活动流：把「后台正在发生什么」推到用户眼前。

[2026-10-02 新增] 解决的问题有两个，根子是同一个：**后台干活的进度看不见**。

  1. 子 agent / 后台任务跑的时候，只在服务端 stderr 打日志，用户看不到
  2. 定时任务启动时，它的提示词和结果只打到服务端 stdout + 一条通知，
     前台 TUI 里毫无动静，看起来「什么都没发生」

本模块提供一条统一的活动流：

  进程内环形缓冲（带序号）  ── 客户端轮询增量拉取 ──> 前台 TUI 渲染
        │
        └── 节流推到手机通知栏（原地更新，不刷屏）

为什么不用 sse.SSEManager 做唯一通道：SSE 是「连接期间」的推送，客户端
断线重连就丢；而定时任务可能在用户没开 TUI 的时候跑完。环形缓冲保证
「事后也能拉到」，SSE 只是加速。
"""
from __future__ import annotations

import os
import re
import subprocess
import shutil
import threading
import time
from .quiet import note as _qnote

MAX_KEEP = 200            # 环形缓冲保留条数
NOTIFY_MIN_GAP = 2.0      # 同一个 id 的最小更新间隔（秒），防刷屏
NOTIFY_ID = "xlly-bg"     # 通知 id：同 id 原地更新，不会堆一屏
LOG_DIR = "tasklogs"      # 完整内容落盘目录（通知里放不下就靠它）
# [2026-10-02] 原来通知内容被砍到 180 字，用户反馈「看不到它干了什么」。
# 现在不截断：内容原样交给通知，同时全文落盘并把文件路径做成按钮。
# 三重保障——系统折行、通知被收起、设备限制，任何一层失效都还有下一层。
NOTIFY_CONTENT_LIMIT = 4000

_lock = threading.Lock()
_buf = []                 # [{"seq":int,"ts":str,"kind":str,"text":str,"meta":dict}]
_seq = 0
_notify_enabled = True


def _have(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def _now() -> str:
    return time.strftime("%H:%M:%S")


def push(kind: str, text: str, meta: dict = None, notify: bool = True) -> int:
    """记一条活动。返回序号。

    kind 取值约定（客户端按 kind 决定怎么渲染）：
      task_start   定时任务启动（text = 任务的提示词，TUI 当用户输入那样显示）
      task_done    定时任务完成（text = 结果摘要）
      task_error   定时任务异常
      subagent     子 agent 进度（text = 状态行）
      task_queue   后台任务队列的状态变化
    """
    global _seq
    entry = {
        "seq": 0,
        "ts": _now(),
        "kind": str(kind),
        "text": str(text or "")[:2000],
        "meta": meta or {},
    }
    with _lock:
        _seq += 1
        entry["seq"] = _seq
        _buf.append(entry)
        if len(_buf) > MAX_KEEP:
            del _buf[:len(_buf) - MAX_KEEP]
        seq = _seq

    # 全文落盘：通知栏再长也可能被系统折行/收起，文件是最后的事实来源
    try:
        entry["file"] = _write_full_log(entry)
    except Exception:
        entry["file"] = ""

    # 广播：连着的客户端立刻能看到，不用等轮询
    try:
        from .server import sse as _sse
        _sse.publish("activity", entry)
    except Exception as _e:
        _qnote(_e, "activity.py:87")

    if notify:
        _maybe_notify(entry)
    return seq


def _write_full_log(entry: dict) -> str:
    """把完整内容写到 $XLLY_DATA/logs/tasklogs/<key>.txt，返回绝对路径。

    用 .txt 后缀是为了 termux-open 能落到文本编辑器里打开（.log 常常
    没有关联应用）。同一条任务的多条活动追加进同一个文件，这样启动时
    的提示词和结束时的结果在同一个文件里，能连着看。
    """
    try:
        from . import config
        d = os.path.join(config.ROOT_DIR, "logs", LOG_DIR)
        os.makedirs(d, exist_ok=True)
        meta = entry.get("meta") or {}
        key = str(meta.get("id") or "misc")
        key = re.sub(r"[^A-Za-z0-9_.-]", "_", key)[:40] or "misc"
        path = os.path.join(d, "%s.txt" % key)
        with open(path, "a", encoding="utf-8") as f:
            f.write("===== [%s] %s =====\n" % (entry.get("ts", ""), entry.get("kind", "")))
            f.write(str(entry.get("text", "")))
            f.write("\n\n")
        return os.path.abspath(path)
    except Exception:
        return ""


def write_task_log(key: str, title: str, text: str) -> str:
    """往任务日志文件追加一段（不经过活动流，纯落盘）。

    [2026-10-02 新增] 用户反馈「查看完整结果不完整，我要整个开始过程结束」。
    原来的日志只有 task_start 和 task_done 两条，中间"调了哪些工具、
    每一步返回了什么"完全没记——那才是过程。这个函数给执行侧直接调，
    每完成一步就追加一段，日志就完整了。
    """
    try:
        from . import config
        d = os.path.join(config.ROOT_DIR, "logs", LOG_DIR)
        os.makedirs(d, exist_ok=True)
        k = re.sub(r"[^A-Za-z0-9_.-]", "_", str(key or "misc"))[:40] or "misc"
        path = os.path.join(d, "%s.txt" % k)
        with open(path, "a", encoding="utf-8") as f:
            f.write(str(text))
            if not str(text).endswith("\n"):
                f.write("\n")
        return os.path.abspath(path)
    except Exception:
        return ""


def since(seq: int, limit: int = 50) -> list:
    """取序号大于 seq 的活动（增量拉取）。"""
    try:
        seq = int(seq)
    except Exception:
        seq = 0
    with _lock:
        out = [e for e in _buf if e["seq"] > seq]
    return out[:limit]


def snapshot(n: int = 20) -> list:
    """最近 n 条。"""
    with _lock:
        return list(_buf[-max(1, int(n)):])


def latest_seq() -> int:
    with _lock:
        return _seq


def reset():
    """清空（测试用）。"""
    global _buf, _seq
    with _lock:
        _buf = []
        _seq = 0
        _last_notify.clear()


def set_notify(on: bool):
    global _notify_enabled
    _notify_enabled = bool(on)


# ── 通知栏桥接 ───────────────────────────────────────────
# [2026-10-02 改] 需求反转：定时任务改成纯后台运行，前台 TUI 不显示，
# 全靠通知栏告知。于是这里要满足三件事：
#   1. 启动就通知（原来是 notify=False，用户看不到"开始跑了"）
#   2. 结束也通知，而且不能被启动那条覆盖掉 —— 用同一个 id 原地更新，
#      通知会从「运行中」变成「完成」，一眼能看出终态
#   3. 每个任务一个独立 id：两个任务同时跑时不会互相顶掉
_last_notify = {}          # id -> 上次通知时间（按 id 节流，不是全局）
NOTIFY_MIN_GAP = 3.0       # 同一个 id 的最小更新间隔（秒）


def _notify_id(entry: dict) -> str:
    """通知 id。定时任务按任务 id 分开，其余活动共用一条。"""
    kind = entry.get("kind", "")
    meta = entry.get("meta") or {}
    tid = meta.get("id")
    if kind.startswith("task_") and tid:
        return "xlly-task-%s" % tid
    return NOTIFY_ID


def _maybe_notify(entry: dict):
    """节流地更新通知栏。

    节流按 id 走：定时任务的通知不该被子 agent 的高频进度顶掉，
    反过来也一样。全局节流会让"启动通知"莫名其妙消失。
    """
    if not _notify_enabled or not _have("termux-notification"):
        return False
    nid = _notify_id(entry)
    kind = entry.get("kind", "")
    # [2026-10-02 fix] 终态通知永不节流。
    # 实测踩到：task_start 与 task_done 落在同一个 3 秒窗口内时，
    # done 被节流丢掉，通知栏永远停在「运行中」——正好违反"结束也要显示"。
    # 进度类（task_start/subagent）可以节流，结果类（done/error）必须发。
    if kind not in ("task_done", "task_error"):
        now = time.time()
        if now - float(_last_notify.get(nid, 0) or 0) < NOTIFY_MIN_GAP:
            return False
        _last_notify[nid] = now
    else:
        _last_notify[nid] = time.time()
    try:
        content = str(entry.get("text", ""))
        if NOTIFY_CONTENT_LIMIT and len(content) > NOTIFY_CONTENT_LIMIT:
            # 兜底上限，只防极端情况（正常任务结果远小于此）
            content = content[:NOTIFY_CONTENT_LIMIT] + "\n…（已截断，完整内容见文件）"
        cmd = ["termux-notification",
               "--id", nid,
               "--title", _title_for(entry["kind"], entry),
               "--content", content,
               "--priority", "default" if entry["kind"].startswith("task_") else "low"]
        # 「查看完整结果」按钮：把全文文件用文本编辑器打开。
        # 注意：action 由 dash -c 执行且【丢失 $PATH】，所以必须用
        # termux-open 的绝对路径，不能只写命令名。
        fp = entry.get("file") or ""
        opener = shutil.which("termux-open")
        if fp and opener:
            cmd += ["--button1", "查看完整结果",
                    "--button1-action", "%s '%s'" % (opener, fp)]
        subprocess.run(cmd, timeout=4, capture_output=True)
        return True
    except Exception:
        return False


def _title_for(kind: str, entry: dict = None) -> str:
    meta = (entry or {}).get("meta") or {}
    name = meta.get("name") or ""
    if kind == "task_start":
        return "XLLY · 运行中：%s" % (name or "定时任务")
    if kind == "task_done":
        return "XLLY · 完成：%s" % (name or "定时任务")
    if kind == "task_error":
        return "XLLY · 失败：%s" % (name or "定时任务")
    return {
        "subagent": "XLLY · 子 agent 运行中",
        "task_queue": "XLLY · 后台任务",
    }.get(kind, "XLLY · 后台活动")


def clear_notification(task_id: str = ""):
    """清通知。传 task_id 只清那个任务，不传清聚合那条。"""
    if not _have("termux-notification-remove"):
        return False
    nid = ("xlly-task-%s" % task_id) if task_id else NOTIFY_ID
    try:
        subprocess.run(["termux-notification-remove", nid],
                       timeout=3, capture_output=True)
        return True
    except Exception:
        return False


# ── 给客户端渲染用的一行摘要 ─────────────────────────────
def render_line(entry: dict) -> str:
    """把一条活动渲染成 TUI 里的一行。"""
    k = entry.get("kind", "")
    ts = entry.get("ts", "")
    txt = entry.get("text", "")
    mark = {"task_start": ">>", "task_done": "[ok]", "task_error": "[!!]",
            "subagent": "->", "task_queue": "[..]"}.get(k, "-")
    return "%s %s %s" % (ts, mark, txt)
