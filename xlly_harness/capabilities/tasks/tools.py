"""任务队列工具注册。"""
from ...tools.registry import ToolResult, tool
from . import queue, worker, notifier

@tool("task_submit",
      "提交后台任务。kind: shell/python/tool/http。"
      "params: shell={cmd} python={code} tool={tool,args} http={url}。"
      "priority 0-9 越小越优先。",
      {"name":{"type":"string"},"kind":{"type":"string"},
       "params":{"type":"object"},"priority":{"type":"integer"}},
      ["name","kind","params"])
def task_submit(name, kind, params, priority=5):
    if not worker.is_running(): worker.start()
    t = queue.Task(name, kind, params, priority=priority)
    queue.submit(t)
    return f"[ok] 已提交 id={t.id} name={name} kind={kind}"

@tool("task_status","查看任务状态。不传 id 返回队列统计。",
      {"id":{"type":"string"}}, [])
def task_status(id=""):
    if not id:
        s = queue.stats(); w = worker.stats()
        return (f"[ok] pending={s['pending']} running={s['running']} "
                f"done={s['done']} orphaned={s['orphaned']} | worker={w}")
    t = queue.get(id)
    if not t: return f"[!!] 未找到 {id}"
    return (f"[ok] {t.id} {t.name} status={t.status} elapsed={t.elapsed()}s "
            f"retries={t.retries} result={str(t.result)[:200] if t.result else '-'}")

@tool("task_queue_list","列出后台任务队列。which: all/pending/running/done",
      {"which":{"type":"string"}}, [])
def task_queue_list(which="all"):
    out = []
    if which in ("all","pending"):
        for t in queue.list_pending(): out.append(f"[P] {t.id} {t.name} p{t.priority}")
    if which in ("all","running"):
        for t in queue.list_running(): out.append(f"[R] {t.id} {t.name} {t.elapsed()}s")
    if which in ("all","done"):
        for t in queue.list_done(20):
            tag = "ok" if t.status=="done" else ("??" if t.status=="unverified" else "!!")
            out.append(f"[{tag}] {t.id} {t.name} {t.status}")
    if which == "all":
        # [2026-11-07 修·重启后全空] 落盘记录现在会被回读；上次进程遗留的
        # pending/running 只展示、不重跑，并明确标注本进程不会执行。
        for t in queue.list_orphans():
            out.append(f"[?] {t.id} {t.name} 上次进程遗留 status={t.status}"
                       "（本进程不执行）")
    return "\n".join(out) if out else "(空)"

@tool("task_cancel","取消排队任务（只能取消 pending；运行中/终态如实说明）。",
      {"id":{"type":"string"}},["id"])
def task_cancel(id):
    # [2026-11-07 修·语义误导] 旧实现只会说"不在队列"：已完成、运行中、
    # 根本不存在三种情况被混成一句话。现在按真实状态给证据式回执，
    # 并且只有真的从 pending 取消成功才报 [ok]。
    t = queue.get(id)
    if not t:
        return f"[!!] 未找到任务 {id}：队列、运行中与历史记录里都没有"
    if queue.is_orphan(id):
        return (f"[!!] 未取消 {id}：上次进程遗留（status={t.status}），"
                "本进程不会执行")
    if t.status == queue.PENDING:
        c = queue.cancel(id)
        if c: return f"[ok] 已取消 {id}（pending -> cancelled）"
        now = queue.get(id)
        return (f"[!!] 取消失败 {id}：任务已被 worker 取走"
                f"（当前 {getattr(now, 'status', 'unknown')}）")
    if t.status == queue.RUNNING:
        return f"[!!] 未取消 {id}：任务正在执行，worker 没有中断机制"
    return f"[!!] 未取消 {id}：任务已是终态 {t.status}，取消不适用"

@tool("task_notify_test","测试通知渠道（只验证是否发出，不验证对端收到）。",{},[])
def task_notify_test():
    # [2026-11-07 修·恒成功] 旧回执无条件写 [ok]，即使 termux 命令根本不存在。
    # 现在区分"未发出"与"已发出但无法确认对端收到"，两者都不算成功。
    r = notifier.notify_event("test","done",{"name":"notify-test"})
    sent = [c for c, ok in r if ok]
    missed = [c for c, ok in r if not ok]
    if not sent:
        return ToolResult(
            "[未验证] 通知未发出：没有可用通道（%s）"
            % (", ".join(missed) or "未配置通道"), ok=False)
    return ToolResult(
        "[未验证] 已发出（%s），但无法确认对端收到；未发出的通道：%s"
        % (", ".join(sent), ", ".join(missed) or "无"), ok=False)
