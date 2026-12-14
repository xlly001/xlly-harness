import json
from .registry import ToolResult, tool
from ..storage import jobs as jobstore
from ..quiet import note as _qnote


@tool("run_shell_bg", "后台执行命令，返回 job_id。适合编译、下载、长任务。",
      {"command": {"type": "string"}, "name": {"type": "string"}}, ["command"])
def _bg(command, name=""):
    r = jobstore.start(command, name)
    if isinstance(r, tuple):
        return f"[错误] {r[1]}"
    return f"已启动后台任务 {r}（{name or command[:30]}）"


@tool("job_status", "查询后台任务状态（含 xlly 重启前遗留的任务）。",
      {"job_id": {"type": "string"}}, ["job_id"])
def _status(job_id):
    st = jobstore.poll(job_id)
    if st:
        return json.dumps(st, ensure_ascii=False)
    # [2026-10-08] 重启后内存里没有 Popen 句柄，但 index.json 还留着记录。
    # 这时要如实回报持久化的状态（running/dead/done），而不是谎报「未知任务」
    # ——那会让模型以为任务丢了，然后重跑一遍，产生重复副作用。
    try:
        for ent in jobstore.list_all():
            if str(ent.get("jid")) == str(job_id):
                return json.dumps(ent, ensure_ascii=False)
    except Exception as _e:
        _qnote(_e, "tools/jobs_tools.py:28")
    return f"[错误] 未知任务 {job_id}"


@tool("job_tail", "查看后台任务最近输出。",
      {"job_id": {"type": "string"}, "lines": {"type": "integer"}}, ["job_id"])
def _tail(job_id, lines=40):
    return jobstore.tail(job_id, lines)


@tool("job_kill", "终止后台任务（重启前遗留的也会按 pid 收整棵树）。",
      {"job_id": {"type": "string"}}, ["job_id"])
def _kill(job_id):
    ok, msg = jobstore.kill(job_id)
    # [2026-11-07 修·判定失真] 旧实现丢掉 ok、只回 msg："任务不存在"没有任何
    # 错误前缀，result_ok() 把它判成功。用 ToolResult 把事实带给判定层。
    return ToolResult(msg, ok=ok)


@tool("job_list", "列出所有后台任务（含 xlly 重启前遗留的持久化记录）。", {}, [])
def _list():
    """合并视图：内存里的活任务 + index.json 里的历史记录。

    为什么要有这个工具：以前只能凭 job_id 单查，重启后连「有哪些任务」
    都无从得知，孤儿进程就此失联。
    """
    try:
        items = jobstore.list_all()
    except Exception as e:
        return f"[错误] {e}"
    if not items:
        return "(无后台任务)"
    out = []
    for it in items:
        out.append("%s  [%s]  pid=%s  %s" % (
            it.get("jid"), it.get("status"), it.get("pid"),
            (it.get("name") or it.get("cmd") or "")[:60]))
    return "\n".join(out)
