"""任务追踪工具：让 agent 维护跨轮次的任务清单与进度。

补齐通用 agent 的一块能力缺口——现有 queue_task 是「后台待处理队列」，
子 agent 是「一次性派发」，都缺少 agent 自己跨轮次跟踪多步任务的手段。
本模块提供轻量、持久、按会话隔离的待办清单。
"""
from .registry import tool
from ..storage import tasks as store
from ..storage import task_checkpoint as ckpt
from ..state import STATE


def _sess():
    return STATE.get("session") or "main"


def _status_mark(s):
    return {"pending": "[ ]", "in_progress": "[>]",
            "done": "[x]", "blocked": "[!]"}.get(s, "[?]")


def _render(items, title="任务清单"):
    if not items:
        return "(清单为空)"
    lines = [f"{title}（共 {len(items)} 项）"]
    for it in items:
        mark = _status_mark(it.get("status"))
        pr = it.get("priority") or 0
        prs = f" P{pr}" if pr else ""
        par = f" ^>{it['parent']}" if it.get("parent") else ""
        lines.append(f"  {mark} {it['id']}{prs}{par} {it['title']}")
        if it.get("note"):
            lines.append(f"        {it['note']}")
    return "\n".join(lines)


def _bar(done, total, width=20):
    if total <= 0:
        return ""
    filled = int(round(width * done / total))
    return "[" + "#" * filled + "-" * (width - filled) + "]"


@tool("task_add",
      "往当前会话的任务清单加一项待办。返回任务 id，后续用 id 更新。"
      "priority 越大越优先（默认 0）；parent 可填父任务 id 做子任务。",
      {"title": {"type": "string"},
       "note": {"type": "string"},
       "priority": {"type": "integer"},
       "parent": {"type": "string"}},
      ["title"])
def _task_add(title, note="", priority=0, parent=""):
    if not (title or "").strip():
        return "[错误] 标题不能为空"
    t = store.add(_sess(), title, note=note,
                  priority=priority, parent=parent)
    return f"已加入任务 {t['id']}：{t['title']}"


@tool("task_list",
      "列出当前会话的任务清单。status 可选 pending/in_progress/done/blocked，"
      "不传则列全部。要看已保存的**任务断点**（存档点）请传 mode='checkpoints'。",
      {"status": {"type": "string"}, "mode": {"type": "string"}}, [])
def _task_list(status="", mode=""):
    # [0.28 断点] 断点也需要一个列表入口，但 task_list 这个名字已经被上面这份
    # 待办清单占着（registry 按名字去重，同名只保留一个实现）。为了两边都不丢：
    # 默认行为**一个字都不改**（仍然列待办），列断点必须显式 mode="checkpoints"。
    if str(mode or "").strip().lower() in ("checkpoints", "checkpoint", "ckpt",
                                           "archive", "断点", "存档"):
        return _render_ckpts()
    items = store.listing(_sess(), status or None)
    return _render(items)


@tool("task_update",
      "更新任务：改状态 status、备注 note、优先级 priority。"
      "status 取值 pending/in_progress/done/blocked。",
      {"id": {"type": "string"},
       "status": {"type": "string"},
       "note": {"type": "string"},
       "priority": {"type": "integer"}},
      ["id"])
def _task_update(id, status=None, note=None, priority=None):
    kw = {}
    if status is not None:
        kw["status"] = status
    if note is not None:
        kw["note"] = note
    if priority is not None:
        kw["priority"] = priority
    if not kw:
        return "[错误] 没有要更新的字段"
    t, err = store.update(_sess(), id, **kw)
    if err:
        return f"[错误] {err}"
    return f"已更新 {t['id']}：状态={t['status']}，标题={t['title']}"


@tool("task_done", "把任务标记为完成。", {"id": {"type": "string"}}, ["id"])
def _task_done(id):
    t, err = store.update(_sess(), id, status="done")
    if err:
        return f"[错误] {err}"
    return f"已完成 {t['id']}：{t['title']}"


@tool("task_remove", "从清单删除一个任务。", {"id": {"type": "string"}}, ["id"])
def _task_remove(id):
    n = store.remove(_sess(), id)
    return f"已删除 {id}" if n else f"[错误] 任务不存在：{id}"


@tool("task_clear",
      "清理清单。默认只清已完成项，done_only=False 则清空全部。",
      {"done_only": {"type": "boolean"}}, [])
def _task_clear(done_only=True):
    n = store.clear(_sess(), done_only=done_only)
    return (f"已清理 {n} 项" + ("（仅已完成）" if done_only else "（全部）"))


@tool("task_summary", "查看当前会话任务进度概览。", {}, [])
def _task_summary():
    s = store.summary(_sess())
    total = s["total"]
    done = s.get("done", 0)
    pct = int(round(done * 100 / total)) if total else 0
    bar = _bar(done, total)
    doing = s.get("in_progress", 0)
    pend = s.get("pending", 0)
    blk = s.get("blocked", 0)
    return (f"进度 {done}/{total}  {bar}  {pct}%\n"
            f"进行中 {doing} / 待办 {pend} / 阻塞 {blk} / 完成 {done}")


# ── 0.28 新增：任务断点（存/取存档点）────────────────────────────
# 存储层在 storage/task_checkpoint.py：一个断点一个 JSON，带会话/目录/模型/
# 预设/子任务/结论/历史尾巴。这里只负责「取活历史 → 存」和「读出来给人看」。


def _ckpt_when(s):
    """时间戳显示：断点里存的是 "YYYY-MM-DD HH:MM:SS"，原样给就行。"""
    return str(s or "").replace("T", " ")[:19]


def _render_ckpt(d):
    """把一个断点渲染成人能读的几行。"""
    lines = [f"断点 {d.get('task_id', '')}：{d.get('title') or '（无标题）'}",
             f"  状态：{d.get('status')}    进度：第 {d.get('step', 0)} 步",
             f"  会话：{d.get('workspace')}/{d.get('session')}",
             f"  目录：{d.get('cwd')}",
             f"  模型：{d.get('model')}    预设：{d.get('preset') or '-'}",
             f"  保存于：{_ckpt_when(d.get('updated'))}"
             f"（{d.get('origin') or 'manual'}）"]
    subs = d.get("subtasks") or []
    if subs:
        lines.append(f"  子任务（{len(subs)} 项）：")
        for it in subs[:20]:
            note = f"  — {it.get('note')}" if it.get("note") else ""
            lines.append(f"    {_status_mark(it.get('status'))} "
                         f"{it.get('title')}{note}")
    pins = d.get("pins") or []
    if pins:
        lines.append("  钉住的结论：")
        for p in pins[:10]:
            lines.append(f"    · {p}")
    tail = d.get("history_tail") or []
    if tail:
        ref = d.get("history_ref") or {}
        lines.append(f"  历史尾巴（{len(tail)} 条，全量在 {ref.get('db', 'history.db')}"
                     f" 的 {ref.get('ws')}/{ref.get('sn')}，共 {ref.get('count')} 条）：")
        for m in tail[-4:]:
            c = str(m.get("content") or "").replace("\n", " ")
            lines.append(f"    [{m.get('role')}] {c[:120]}")
    if d.get("last_tool"):
        lines.append(f"  最后动作：{d['last_tool']}")
    return "\n".join(lines)


def _render_ckpts(limit=10):
    """断点列表（工具用）。"""
    items = ckpt.listing(limit=limit)
    if not items:
        return "（还没有保存过断点，用 task_save 存一个）"
    lines = [f"任务断点（最近 {len(items)} 个）："]
    for it in items:
        lines.append(f"  {it.get('task_id')}  [{it.get('status')}]"
                     f"  第 {it.get('step')} 步  {_ckpt_when(it.get('updated'))}"
                     f"  {it.get('title') or '（无标题）'}")
    lines.append("恢复用 task_load task_id=<上面那串>；命令行可敲 /task list。")
    return "\n".join(lines)


@tool("task_save",
      "把当前正在进行的任务存成一个断点（存档点），返回 task_id；之后可以退出，"
      "下次用 task_load 接着干。title 留空则按最近一条用户消息自动起名。",
      {"title": {"type": "string"}}, [])
def _task_save(title=""):
    hist, src = ckpt.live_history()
    tid = ckpt.save(hist, title=title, origin="manual")
    if not tid:
        return "[错误] 断点保存失败（数据目录不可写或配置异常）"
    d = ckpt.load(tid) or {}
    return (f"已保存断点 {tid}：{d.get('title') or '（无标题）'}\n"
            f"  文件：{ckpt.path(tid)}\n"
            f"  进度：第 {d.get('step', 0)} 步，会话 "
            f"{d.get('workspace')}/{d.get('session')}\n"
            f"  子任务：{len(d.get('subtasks') or [])} 项，"
            f"历史尾巴 {len(d.get('history_tail') or [])} 条（{src}）\n"
            f"  恢复：task_load task_id={tid}")


@tool("task_load",
      "读取一个任务断点，返回标题/进度/子任务/结论/历史尾巴，用于「接着上次干」。"
      "task_id 留空则取最近保存的那个。",
      {"task_id": {"type": "string"}}, [])
def _task_load(task_id=""):
    tid = str(task_id or "").strip()
    if not tid:
        items = ckpt.listing(limit=1)
        if not items:
            return "[错误] 还没有任何断点（先用 task_save 存一个）"
        tid = items[0]["task_id"]
    d = ckpt.load(tid)
    if not d:
        return f"[错误] 断点不存在或文件损坏：{tid}"
    return _render_ckpt(d)
