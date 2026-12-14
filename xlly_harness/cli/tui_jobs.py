# -*- coding: utf-8 -*-
"""TUI 后台任务面板（G2）：运行中进程 / agent 队列 / 子 Agent 活动。

[2026-10-27 补齐 P0] 原来 leader `a` 只把活动行当文本复制；`/jobs /joblog /kill`
是 CLI 文本命令，TUI 没有原生面板。本模块把它们收成一个面板：

  · 运行中后台任务（storage/jobs，`/v1/jobs`）：Enter 看输出尾部、k/Del 终止；
  · agent 队列（`/v1/queue`）：只读列出；
  · 子 Agent 活动行：保留原来的复制入口（没有转录存储就说没有）。

依赖约定：方法跑在 `tui_loop.App` 上（`st / client / _notice / _open_text_view /
dirty`）；只读现有 `/v1/jobs*` 与 `/v1/queue`，不新增后端编排。
"""
from __future__ import annotations

from . import tui_app as V


class JobsMixin:
    # ── 后台活动（原 tui_loop._open_activity，迁入本模块）──────────
    def _open_activity(self):
        """后台活动查看（leader a）：活动行 + 末尾「运行中任务/队列」入口。"""
        acts = list(getattr(self, "_activity", []) or [])
        items = []
        if not acts:
            items.append({"label": "（暂无后台活动）",
                          "note": "定时任务/子 agent 动态会出现在这里",
                          "_info": True})
        else:
            items.append({"label": "复制全部活动", "note": "%d 条" % len(acts),
                          "_copy_all": "\n".join(acts)})
            for line in reversed(acts):
                items.append({"label": str(line), "note": "", "_act": str(line)})
        items.append({"label": "运行中任务 / 队列…", "note": "Enter 打开",
                      "_jobs_open": True})
        self.st.dialog = {"kind": "activity", "title": "后台活动",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "",
                          "hint": "Enter 打开/复制 · ↑↓ 滚动 · Esc 关闭"}
        self.dirty = True

    # ── 任务面板 ──────────────────────────────────────────────
    def _open_jobs(self):
        """运行中任务 + agent 队列。数据只读，动作走既有 /v1/jobs*。"""
        if self.client is None:
            self._notice("后端未连接，看不到后台任务")
            return
        jobs, queue = [], []
        err = ""
        try:
            jobs = (self.client.jobs() or {}).get("jobs") or []
        except Exception as e:                               # noqa: BLE001
            err = str(e)
        try:
            d = self.client.queue() or {}
            queue = d.get("queue") or d.get("tasks") or []
        except Exception:                                    # noqa: BLE001
            queue = []
        items = []
        if err:
            items.append({"label": "读取任务失败：%s" % err,
                          "note": "", "_info": True})
        for j in jobs:
            if not isinstance(j, dict):
                continue
            jid = str(j.get("id") or "?")
            name = str(j.get("name") or jid)
            note = "pid %s · %s" % (j.get("pid") or "?",
                                    "接管" if j.get("adopted") else "后台")
            if j.get("cmd"):
                note += " · " + V.U.trunc(str(j.get("cmd")), 56)
            items.append({"label": "▶ %s · %s" % (name, jid), "note": note,
                          "_job": jid, "_name": name})
        for t in queue:
            if isinstance(t, dict):
                txt = (t.get("task") or t.get("text") or t.get("name") or "?")
                status = str(t.get("status") or "")
            else:
                txt, status = str(t), ""
            items.append({"label": "… %s" % V.U.trunc(str(txt), 48),
                          "note": ("队列 %s" % status) if status else "队列",
                          "_queue": str(txt)})
        if not items:
            items.append({"label": "（没有运行中的任务）",
                          "note": "/job 可起后台任务；/queue 看 agent 队列",
                          "_info": True})
        items.append({"label": "刷新", "note": "重新拉取任务与队列",
                      "_refresh": "jobs"})
        self.st.dialog = {"kind": "jobs", "title": "后台任务",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Enter 看输出 · k/Del 终止 · Esc 关闭"}
        self.dirty = True

    def _open_job_tail(self, job_id, name=""):
        """看某个后台任务的输出尾部；没输出 ≠ 失败，要分开说。"""
        jid = str(job_id or "").strip()
        if not jid:
            self._notice("用法：/joblog <id>")
            return
        if self.client is None:
            self._notice("后端未连接，读不到任务输出")
            return
        try:
            r = self.client.job_tail(jid) or {}
        except Exception as e:                               # noqa: BLE001
            self._notice("读取任务输出失败：%s" % e)
            return
        if isinstance(r, dict) and r.get("error"):
            self._notice(str(r.get("error")))
            return
        tail = str((r or {}).get("tail") or "")
        if not tail.strip():
            self._notice("任务在跑，但暂无输出（不是失败；稍后再看）")
            return
        self._open_text_view("任务输出 · %s" % (name or jid), tail)

    def _confirm_kill_job(self, job_id, name=""):
        """终止前二次确认；按服务端真实结果汇报，不谎报。"""
        jid = str(job_id or "").strip()
        if not jid:
            self._notice("用法：/kill <id>")
            return
        items = [{"label": "终止 %s" % (name or jid),
                  "note": "会发送 kill；进程不可恢复", "_kill_job": jid},
                 {"label": "取消", "note": "Esc", "_kill_job": ""}]
        self.st.dialog = {"kind": "confirm_kill_job",
                          "title": "终止后台任务",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Enter 确认 · Esc 取消"}
        self.dirty = True

    def _do_kill_job(self, job_id):
        jid = str(job_id or "").strip()
        if not jid:
            self.st.dialog = None
            self.dirty = True
            return
        if self.client is None:
            r = {"error": "后端未连接"}
        else:
            try:
                r = self.client.job_kill(jid) or {}
            except Exception as e:                           # noqa: BLE001
                r = {"error": str(e)}
        if isinstance(r, dict) and r.get("error"):
            self._notice("终止失败：%s" % r.get("error"))
        else:
            self._notice("已终止 %s：%s"
                         % (jid, (r or {}).get("message") or "ok"))
        self._open_jobs()

    # ── 分发助手：把 tui_loop 的分支行数压到最小 ───────────────
    def _jobs_command(self, text):
        """消费 /jobs /joblog /kill；返回 True = 已处理（tui_loop 不再走 CLI）。"""
        t = str(text or "").strip()
        if t == "/jobs":
            self._open_jobs()
            return True
        if t == "/joblog" or t.startswith("/joblog "):
            self._open_job_tail(t[len("/joblog"):].strip())
            return True
        if t == "/kill" or t.startswith("/kill "):
            self._confirm_kill_job(t[len("/kill"):].strip())
            return True
        return False

    def _jobs_select(self, it):
        """jobs 面板 Enter：刷新 / 看输出 / 队列提示。返回 True = 已处理。"""
        if it.get("_refresh") == "jobs":
            self._open_jobs()
            return True
        jid = str(it.get("_job") or "")
        if jid:
            self._open_job_tail(jid, str(it.get("_name") or ""))
            return True
        if it.get("_queue"):
            self._notice("队列项：%s（暂不支持在这里操作）" % it.get("_queue"))
            return True
        return False

    def _jobs_hotkey(self, k, items, dlg):
        """jobs 面板 k/Del：终止选中任务。返回 True = 已消费按键。"""
        if k not in ("del", "k"):
            return False
        if not items:
            return True
        it = items[int(dlg.get("sel") or 0) % len(items)]
        jid = str(it.get("_job") or "")
        if jid:
            self._confirm_kill_job(jid, str(it.get("_name") or ""))
        return True

    def _confirm_kill_select(self, it):
        """终止确认框 Enter。"""
        jid = str(it.get("_kill_job") or "")
        if not jid:
            self.st.dialog = None
            self.dirty = True
            return
        self._do_kill_job(jid)
