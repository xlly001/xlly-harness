"""后台任务（storage/jobs）的查询与终止。

背景：CLI 有 `/job`（后台启动）、`/jobs`（列出运行中）、`/joblog <id>`（看输出）、
`/kill <id>`（终止）四件事，而 Web 端此前**只有队列页**（`/v1/queue` 是 agent 自己的
任务队列，另一套存储）。真正由 `run_shell_bg` / `run_shell` 超时接管产生的后台进程
（`storage/jobs.JOBS`）在 Web 上**完全看不见**，也杀不掉 —— 这是
`docs/CLI-TO-SAAS.md` 里 `/joblog` 与 `/kill` 两条缺口的由来。

这里只做**暴露**，不新增业务逻辑：
  · 列表与输出都读 `storage/jobs` 既有的 `running()` / `tail()`
  · 终止直接调 `kill()`，并按它的返回值如实汇报（"任务不存在"/"已结束"/"已终止"）
    —— 不把"没杀到"说成"已终止"（这个仓库里"删除/终止类操作谎报成功"已经出现过两次）
"""
from __future__ import annotations

from ..i18n import t as _ti18n


def list_jobs():
    """运行中的后台任务。"""
    from ..storage import jobs as j
    out = []
    for jid, d in j.running():
        proc = d.get("proc")
        out.append({
            "id": jid,
            "name": d.get("name", ""),
            "cmd": d.get("cmd", ""),
            "pid": getattr(proc, "pid", 0),
            # 被接管的进程（run_shell 超时转后台）与主动 run_shell_bg 起的，
            # 在 UI 上是同一类，但标注出来更利于排查
            "adopted": bool(d.get("adopted")),
            "out": d.get("out", ""),
        })
    return {"jobs": out, "count": len(out)}


def job_tail(jid, lines=40):
    """某个后台任务的输出尾部。

    404 与"有任务但没输出"必须分开：前者是调用方 id 错了，后者是命令还没打印东西。
    """
    from ..storage import jobs as j
    jid = str(jid or "").strip()
    if not jid:
        return {"error": _ti18n("api.err.required", field="job id")}, 400
    if jid not in j.JOBS:
        return {"error": _ti18n("job.err.not_found", id=jid)}, 404
    try:
        n = int(lines or 40)
    except Exception:
        n = 40
    n = max(1, min(n, 2000))
    return {"id": jid, "lines": n, "tail": j.tail(jid, n)}


def job_kill(payload):
    """终止后台任务。按 storage/jobs.kill 的真实返回值汇报。"""
    jid = str(payload.get("job_id") or payload.get("id") or "").strip()
    if not jid:
        return {"error": _ti18n("api.err.required", field="job_id")}, 400
    from ..storage import jobs as j
    ok, msg = j.kill(jid)
    if not ok:
        # "任务不存在" 是调用方的问题（404），其它是执行期错误（500）
        code = 404 if "不存在" in str(msg) else 500
        return {"error": str(msg), "job_id": jid}, code
    return {"ok": True, "job_id": jid, "message": str(msg)}