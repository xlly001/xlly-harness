# -*- coding: utf-8 -*-
"""TUI 工作区 / 会话面板（WorkspacesMixin）。

[0.44.2 第十二刀] 从 `tui_loop.py` 整段迁出（13 个方法）：
工作区列表/切换/新建（原生文件夹选择器 + TUI 目录浏览兜底）、会话列表
（`_sessions_payload` / `_open_sessions` / `_show_sessions`）。

与第十一刀不同，这一簇依赖两个模块级 helper：
`_git_branch`（切工作区后刷新分支）与 `_ago_short`（会话列表的相对时间）。
它们先下沉到 `cli/tui_common.py`，本模块与 `tui_loop` 都从那里取 ——
避免 `tui_loop ↔ tui_workspaces` 的循环导入。

纪律：
  · 所有后端调用都经 `self.client`（XllyClient），本模块不拼 HTTP；
  · 失败一律 `_notice` 说出口；目录选择器不可用时**明确降级**到 TUI 目录浏览。
"""
from __future__ import annotations

import os

from .tui_common import _ago_short, _git_branch


class WorkspacesMixin:

    def _workspaces_payload(self):
        return self.client.workspaces(timeout=8) or {}

    def _open_workspaces(self):
        """左下工作区按钮：列出工作区、切换、新建（系统文件夹选择器）。"""
        if self.client is None:
            self._notice("后端未连接，读不到工作区")
            return
        if self._async_ui:
            self._hint("正在读取工作区…", 8)
            self.dirty = True
            self._spawn_job("读取工作区", self._workspaces_payload,
                            self._show_workspaces)
            return
        try:
            r = self._workspaces_payload()
        except Exception as e:                               # noqa: BLE001
            self._notice("读取工作区失败：%s" % e)
            return
        self._show_workspaces(r)

    def _show_workspaces(self, r):
        self.st.hint = ""
        rows = r.get("workspaces") if isinstance(r, dict) else []
        if not isinstance(rows, list):
            rows = []
        cur = str(getattr(self.st, "workspace", "") or "")
        items = []
        for w in rows:
            if not isinstance(w, dict):
                continue
            name = str(w.get("name") or "")
            if not name:
                continue
            cwd = str(w.get("cwd") or "")
            ns = len(w.get("sessions") or [])
            note = ("当前 · " if name == cur else "") + \
                "%d 个对话 · %s" % (ns, cwd)
            items.append({"label": name, "note": note, "_ws": name})
        items.append({"label": "＋ 新建工作区（选择文件夹）…",
                      "note": "打开系统文件夹选择器", "_new_ws": True})
        self.st.dialog = {"kind": "workspaces", "title": "工作区",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "",
                          "hint": "Enter 切换/新建 · 输入筛选 · Esc 关闭"}
        self.dirty = True

    def _switch_workspace(self, name):
        name = str(name or "").strip()
        if not name or self.client is None:
            self._notice("后端未连接，切不了工作区")
            return False
        try:
            r = self.client.workspace_switch(name) or {}
            if r.get("error"):
                raise RuntimeError(str(r.get("error")))
            # [2026-11-08 C-01 修·会丢数据] 切工作区 = 切会话（服务端会一并切到
            # 该工作区的会话），必须接上会话隔离那一套，顺序同
            # `SessionOpsMixin._switch_session`：先 `_retire_old_turn`（代次 +1、
            # 登记迟到 turn_id），再 `_clear_turn_runtime`（清 running/turn_id/
            # 流式态/排队/待答）。改前只清 `st.msgs`，于是三件事同时发生：
            #   ① 旧工作区回合的分片按"仍是本回合"续写进新工作区的对话区；
            #   ② `_reload_history()` 在改会话名之前调用，拉的是**旧**会话历史；
            #   ③ `running/turn_id` 还留在旧回合，用户在新工作区发的第一句话
            #      被 `_start_turn` 判成插话，steer 进旧工作区的旧回合。
            _new_sess = str(r.get("session") or self.st.session or "")
            self._retire_old_turn(_new_sess)
            self._clear_turn_runtime()
            self.st.msgs = []
            # 先把会话名定成新值：`_reload_history()` 按 `st.session` 拉历史。
            self.st.session = _new_sess
            self._notice("已切换到工作区 %s" % name)
            self._reload_history()
            self.refresh_status()
            # refresh_status 可能仍返回旧工作区；以 switch 响应为准
            self.st.workspace = str(r.get("workspace") or name)
            self.st.session = str(r.get("session") or _new_sess)
            if r.get("cwd"):
                self.st.cwd = str(r["cwd"])
                self.st.branch = _git_branch(self.st.cwd)
            self.refresh_sidebar()
            self.dirty = True
            return True
        except Exception as e:                               # noqa: BLE001
            self._notice("切换工作区失败：%s" % e)
            return False

    def _pick_directory_native(self, title="选择工作区目录"):
        """调用系统原生文件夹选择器（实现位于 terminal/services/picker.py）。"""
        if self.services is not None and self.services.picker is not None:
            return self.services.picker.pick_folder(title)
        return None

    def _new_workspace_native(self):
        """新建工作区：优先系统文件夹选择器；真终端放后台避免 UI 冻结。"""
        if self._async_ui:
            self._hint("系统文件夹选择器已打开…", 600)
            self.dirty = True
            self._spawn_job("选择文件夹", self._pick_directory_native,
                            self._workspace_picked)
            return
        self._workspace_picked(self._pick_directory_native())

    def _workspace_picked(self, path):
        if path is None:
            self._notice("系统文件夹选择器不可用，改用 TUI 目录浏览")
            self._open_dir_pick()
            return
        if not path:
            self._notice("已取消（未选择目录）")
            return
        self._create_workspace_from_dir(path)

    def _open_dir_pick(self, path=None):
        """新建工作区 · 选位置：目录浏览对话框（后端 /v1/workspaces/browse）。"""
        if self.client is None:
            self._notice("后端未连接，读不到目录")
            return
        path = str(path or getattr(self.st, "cwd", "") or "").strip()
        try:
            r = (self.client.workspace_browse(path) or {})
            if r.get("error"):
                raise RuntimeError(str(r.get("error")))
        except Exception as e:                               # noqa: BLE001
            self._notice("浏览目录失败：%s" % e)
            return
        cur = str(r.get("path") or path or "")
        items = [{"label": "✔ 用这个目录新建", "_pick": cur}]
        parent = r.get("parent")
        if parent:
            items.append({"label": "…/ 上级目录", "_dir": str(parent)})
        for d in (r.get("items") or []):
            if not isinstance(d, dict):
                continue
            items.append({"label": "▸ " + str(d.get("name") or ""),
                          "_dir": str(d.get("path") or "")})
        self.st.dialog = {
            "kind": "dirpick", "title": "新建工作区 · 选位置（%s）" % cur,
            "items": items, "all": list(items), "sel": 0, "filter": "",
            "hint": "↑↓ 选 · Enter 进入/选定 · Esc 取消"}
        self.dirty = True

    def _create_workspace_from_dir(self, cwd):
        """用选定目录新建工作区（名字取目录名）。"""
        cwd = os.path.expanduser(str(cwd or "").strip())
        name = os.path.basename(os.path.normpath(cwd)) or "workspace"
        self._create_workspace(name, cwd=cwd)

    def _create_workspace(self, name, cwd=None):
        name = str(name or "").strip()
        if not name or self.client is None:
            return
        payload = {"name": name}
        if cwd:
            payload["cwd"] = str(cwd)
        try:
            r = self.client.workspace_create(payload) or {}
            if r.get("error"):
                raise RuntimeError(str(r.get("error")))
            self._notice("工作区已创建：%s" % name)
            self._switch_workspace(str(r.get("workspace") or name))
        except Exception as e:                               # noqa: BLE001
            self._notice("新建工作区失败：%s" % e)
        self.dirty = True

    def _sessions_payload(self):
        if self.client is None:
            return None
        from . import run_cmd
        snap, _why = run_cmd._sessions_snapshot(self.client)
        return snap

    def _open_sessions(self):
        if self.client is not None and self._async_ui:
            self._hint("正在读取会话…", 8)
            self.dirty = True
            self._spawn_job("读取会话", self._sessions_payload,
                            self._show_sessions)
            return
        try:
            snap = self._sessions_payload()
        except Exception as e:                               # noqa: BLE001
            self._notice("读取会话失败：%s" % e)
            snap = None
        self._show_sessions(snap)

    def _show_sessions(self, snap):
        self.st.hint = ""
        items = []
        if snap:
            rows = sorted(
                snap["items"],
                key=lambda it: (0 if it.get("name") == snap.get("current")
                                else 1,
                                -float(it.get("updated") or 0)))
            for it in rows:
                when = _ago_short(it.get("updated"))
                note = ("当前 · %d 条" % it["msgs"]
                        if it["name"] == snap.get("current")
                        else "%d 条" % it["msgs"])
                if when:
                    note += " · " + when
                # [2026-11-03 会话搜索] 最近一句用户话：既能按内容筛选（kw），
                # 也直接显示在 note 里 —— 用户记得的是"那个说 sqlite 迁移的会话"。
                prev = " ".join(str(it.get("preview") or "").split())
                if prev:
                    shown = prev if len(prev) <= 28 else prev[:27] + "…"
                    note += " · " + shown
                items.append({"label": it.get("title") or it["name"],
                              "note": note, "_name": it["name"],
                              "kw": prev})
        if not items:
            items = [{"label": "(没有会话)", "note": ""}]
        self.st.dialog = {"kind": "sessions", "title": "Sessions",
                          "items": items,
                          "all": list(items), "sel": 0, "filter": "",
                          "hint": "Enter 切换 · Ctrl+N 新建 · Ctrl+R 重命名 · Del 删除 · "
                                 "Ctrl+F 分叉 · 输入筛选 · Esc 关闭"}
        self.dirty = True
