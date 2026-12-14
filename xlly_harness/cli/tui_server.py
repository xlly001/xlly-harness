# -*- coding: utf-8 -*-
"""TUI 服务端生命周期与轮询：连后端、定时刷新、计划/活动轮询、历史装载。

[2026-10-22 · 路线图 0.35「TUI 拆模块」第三刀]
从 `tui_loop.py` 迁出（先搬后改：行为零变更）。

职责边界：
  · 连接/重连后端（`_start_connect` / `_connect_worker`）
  · 5 秒一次的定时刷新（`_refresh_periodic`，后台线程，主线程只重绘）
  · 计划待批准 / 活动流轮询（`_poll_plan` / `_poll_activity` / `_plan_action`）
  · 会话历史装载（`_load_history`）
真正的引擎与协议都在服务端；这里只做「拉取 -> 写 st -> 标脏」。

依赖约定：方法跑在 `tui_loop.App` 上，`st / client / events / dirty /
_notice / _hint / say / _poll_goal ...` 由 App 提供；本模块不反向 import
tui_loop。
"""
from __future__ import annotations

import json
import os
import threading
import time

from . import tui_app as V


class ServerMixin:
    """服务端连接、定时刷新与历史/计划/活动轮询。"""

    def _refresh_periodic(self):
        """定时刷新（5 秒一次）：**在后台线程跑**，主线程只管重绘。

        [2026-10-20 性能] 原来这五件事都在主线程同步做：status / sidebar /
        activity / plan / goal，每个 HTTP 超时 6~8 秒。后端一慢（大仓库 status、
        手机热点、远端子 agent），主循环就被按在地上：输入延迟、Esc 没反应、
        界面像卡住。现在整体丢到后台线程，主线程只等一个 `_refresh_done` 事件。
        """
        if getattr(self, "_refresh_busy", False):
            return          # 上一轮还没回来：不叠加
        self._refresh_busy = True

        def _work():
            try:
                # 不在外层判 connected：各 refresh_* 自己会判（status 只要 client 在就拉，
                # 侧栏/活动/计划/目标各自有 client + connected 双条件）。外层再判一次反而
                # 会在 connected 标记短暂为 False 时把整轮刷新吞掉。
                self.refresh_status()
                self.refresh_sidebar()
                self._poll_activity()
                self._poll_plan()
                self._poll_goal()
            finally:
                self._refresh_busy = False
                self.events.put(("_refresh_done", {}))

        threading.Thread(target=_work, daemon=True).start()

    def _start_connect(self):
        """启动/重试后端连接（后台线程，不阻塞首帧）。"""
        if self.client is not None and self.st.connected:
            self.st.connecting = False
            return
        if os.environ.get("XLLY_TUI_OFFLINE"):
            self.st.connecting = False
            self._startup_notice("离线模式（XLLY_TUI_OFFLINE=1）：未连接后端")
            return
        if getattr(self, "_connecting", False):
            return
        self._connecting = True
        self.st.connecting = True
        self.st.connected = False
        # [2026-10-26 审计] 重连后后端可能是新进程、模式状态已丢：标记闸门
        # 需要重新同步，下一次 refresh_status 会在「配置=plan」时补发一次开闸。
        self._readonly_synced = False
        self.dirty = True
        import threading
        threading.Thread(target=self._connect_worker, daemon=True).start()

    def _maybe_key_hint(self):
        """连接成功但当前模型没有 Key：状态行提示一次 /connect（不挡操作）。

        [2026-10-27 用户体验] `xlly tui` 没有 REPL 的 `ensure_api_key` 引导，
        新用户会直接发消息、等一轮才看到 401。这里在首连后用 60 秒提示补位；
        5 分钟内不重复，避免每次重连都刷。
        """
        try:
            now = time.time()
            if now - float(getattr(self, "_key_hint_at", 0) or 0) < 300:
                return
            from .. import model_keys
            cfg = self._cfg_get()
            mid = str(model_keys.current_model_id(cfg) or "")
            if not mid or model_keys.is_configured(mid, cfg):
                return
            self._key_hint_at = now
            self.st.hint = "未配置模型 Key：按 /connect 配置（Ctrl+P → 模型 也可）"
            self.st.hint_until = now + 60
            self.dirty = True
        except Exception:                                    # noqa: BLE001
            pass

    def _ui_cfg(self):
        """当前 ui 段配置（拿不到就空 dict）。连接线程里也能安全调用。

        `_cfg_get()` 会缓存 web_config 结果；连接阶段先取一次，后续
        设置面板与 refresh_status 都复用，不额外打接口。
        """
        try:
            cfg = self._cfg_get()
        except Exception:                                    # noqa: BLE001
            cfg = {}
        ui = cfg.get("ui") if isinstance(cfg, dict) else None
        return ui if isinstance(ui, dict) else {}

    def _want_auto_resume(self):
        """设置项「自动接续会话」是否开启（缺省开）。"""
        return bool(self._ui_cfg().get("auto_resume_session", True))

    def _resume_plan(self, snap, ui_cfg=None):
        """返回 (要切换到的会话 dict | None, 是否回放历史)。

        [2026-10-22] 把「接不接续、要不要回放」从连接线程里拆成纯函数，
        方便测试；设置关掉时不读会话列表、也不动 current。
        """
        ui = ui_cfg if isinstance(ui_cfg, dict) else self._ui_cfg()
        if not bool(ui.get("auto_resume_session", True)):
            return None, False
        best = self._pick_resume_session(snap)
        if best is None:
            return None, False
        return best, bool(ui.get("resume_history", True))

    def _pick_resume_session(self, snap):
        """挑「最值得续接」的会话：当前会话有内容就续它，否则最近更新的非空会话。

        [2026-10-22 用户反馈]「启动后不能自己跳到最佳对话，默认带创建新对话」。
        原来客户端只拉当前会话的 history：服务端 current 还停在空会话（或上次
        退出时的默认名）时，界面就是一片欢迎屏，用户明明有最近的对话却要手点。
        这里只做选择，不创建任何会话：一个非空会话都没有时返回 None。
        """
        if not isinstance(snap, dict):
            return None
        items = [it for it in (snap.get("sessions") or [])
                 if isinstance(it, dict) and it.get("name")]
        if not items:
            return None

        def _msgs(it):
            try:
                return int(it.get("msgs") or 0)
            except (TypeError, ValueError):
                return 0

        cur = str(snap.get("current") or "")
        cur_it = next((it for it in items if str(it.get("name")) == cur), None)
        if cur_it is not None and _msgs(cur_it) > 0:
            return cur_it
        real = [it for it in items if _msgs(it) > 0]
        if not real:
            return None
        real.sort(key=lambda it: -float(it.get("updated") or 0))
        return real[0]

    def _connect_worker(self):
        try:
            from .session import connect
            spawn = not bool(os.environ.get("XLLY_SERVER"))
            client, alive = connect(spawn=spawn, log=self.say)
        except Exception as e:                               # noqa: BLE001
            self.events.put(("_connected", {"client": None, "alive": False,
                                            "error": str(e)}))
            return
        hist = None
        auto_session = ""
        if alive and not os.environ.get("XLLY_TUI_NO_HISTORY"):
            snap = None
            try:
                snap = client.sessions()
            except Exception:                                # noqa: BLE001
                snap = None
            if isinstance(snap, dict):
                best, want_hist = self._resume_plan(snap)
                try:
                    if best is not None:
                        if str(best.get("name")) != str(snap.get("current") or ""):
                            client.switch_session(best["name"])
                            auto_session = str(best["name"])
                        if want_hist:
                            # [2026-11-08 task-7] 接续的就是 best 这个会话：显式点名，
                            # 别靠客户端/服务端的全局 current（多客户端共用后端会串）。
                            hist = client.history(str(best.get("name") or "") or None)
                    # best 为 None：没有可接续的会话（或用户关了自动接续）——
                    # 不建会话、不回放，界面停在欢迎屏，等用户发第一条消息。
                except Exception:                            # noqa: BLE001
                    hist = None
            else:
                # 会话列表拿不到（老服务端）：退回原来的「读当前会话」。
                # [2026-11-08 task-7·保持原样] 这里在 `_connect_worker` 后台线程里，
                # 此刻 `st.session` 还是启动占位名（还没经过 status 投影），传它
                # 比不传更糟：只能让客户端按自己的 session/服务端 current 兜底。
                try:
                    hist = client.history()
                except Exception:                            # noqa: BLE001
                    hist = None
        self.events.put(("_connected", {"client": client, "alive": alive,
                                        "history": hist,
                                        "auto_session": auto_session}))

    def _load_history(self, hist):
        """把当前会话最近的消息灌进对话区（思考/正文/工具都还原，最多 200 条原始消息）。"""
        if not isinstance(hist, dict) or self.st.msgs:
            return
        raw = hist.get("messages") or []
        if not isinstance(raw, list):
            return
        msgs = []
        tool_by_id = {}
        for it in raw[-200:]:
            if not isinstance(it, dict):
                continue
            role = str(it.get("role") or "")
            content = it.get("content")
            if role == "user":
                if isinstance(content, str) and content.strip():
                    msgs.append(V.Msg("user", content.strip(),
                                      ts=float(it.get("ts") or 0)))
            elif role == "assistant":
                # [2026-10-24 用户反馈「历史对话最后一行 Build 模型会消失」]
                # 历史文件不存 meta，回放时用「模式 + 当前模型」补回来，
                # 否则重开会话后每条助手消息都少了底部那行 meta。
                _meta = str(it.get("meta") or "")
                if not _meta:
                    _md = str(it.get("mode") or "").strip().lower()
                    _mlab = {"build": "Build", "plan": "Plan",
                             "goal": "Goal", "chat": "Chat",
                             "team": "Team"}.get(_md)
                    if not _mlab:
                        _am = str(getattr(self.st, "agent_mode", "") or "").lower()
                        _mlab = {"build": "Build", "plan": "Plan",
                                 "goal": "Goal", "chat": "Chat",
                                 "team": "Team"}.get(_am, "Build")
                    _mparts = [_mlab]
                    _mm = str(it.get("model") or "").strip() or str(
                        getattr(self.st, "model", "") or "")
                    if _mm:
                        _mparts.append(_mm)
                    _el = float(it.get("elapsed") or 0.0)
                    if _el > 0:
                        _mparts.append("%.1fs" % _el)
                    _meta = " · ".join(_mparts)
                reason = it.get("reasoning_content") or it.get("reasoning")
                if isinstance(reason, str) and reason.strip():
                    msgs.append(V.Msg("thinking", reason.strip(),
                                      ts=float(it.get("ts") or 0)))
                if isinstance(content, str) and content.strip():
                    msgs.append(V.Msg("assistant", content.strip(),
                                      ts=float(it.get("ts") or 0),
                                      meta=_meta))
                calls = it.get("tool_calls")
                if isinstance(calls, str):
                    try:
                        calls = json.loads(calls)
                    except (ValueError, TypeError):
                        calls = []
                if isinstance(calls, list):
                    for c in calls:
                        if not isinstance(c, dict):
                            continue
                        fn = c.get("function") if isinstance(c.get("function"), dict) else c
                        name = str(fn.get("name") or c.get("name") or "?")
                        args = fn.get("arguments") if isinstance(fn, dict) else None
                        if isinstance(args, str):
                            try:
                                args = json.loads(args)
                            except (ValueError, TypeError):
                                pass
                        m = V.Msg("tool", name=name,
                                  args=args if isinstance(args, dict) else {})
                        msgs.append(m)
                        cid = str(c.get("id") or "")
                        if cid:
                            tool_by_id[cid] = m
            elif role == "tool":
                out = content if isinstance(content, str) else ""
                m = tool_by_id.get(str(it.get("tool_call_id") or ""))
                if m is not None:
                    m.preview = out[:800]
                    # [2026-12-08] 历史接口返回的是 history 中的工具内容
                    # （通常已按 HISTORY_TOOL_CHARS 收紧），不是原始输出。
                    # 这份内容可作为展开详情，但仍按事件 full 的 8000 字符
                    # 上限保护内存；preview 的 800 字符摘要口径不变。
                    m.full = out[:8000]
                    m.lines_n = out.count("\n") + (1 if out else 0)
                    _low = out.lstrip().lower()
                    m.ok = not (_low.startswith("[!!]")
                                or _low.startswith("[!]")
                                or _low.startswith("x ")
                                or _low.startswith("错误")
                                or _low.startswith("失败"))
        if not msgs:
            return
        self.st.msgs = msgs
        self.st.follow = True
        self.st.view_top = None
        self._hint("已载入当前会话最近 %d 段历史 · ctrl+x l 切换会话" % len(msgs))
        self.dirty = True

    def _poll_plan(self):
        """轮询 /v1/plan/pending：计划进入待批准时在底部弹面板。"""
        if self.client is None or not self.st.connected:
            return
        try:
            r = self.client.plan_pending(timeout=6)
        except Exception:                                    # noqa: BLE001
            return
        if not isinstance(r, dict):
            return
        modes = list(r.get("modes") or [])
        phase = str(r.get("phase") or "idle")
        if modes and phase not in ("idle", "done"):
            new_mode = {"modes": modes, "phase": phase,
                        "goal": str(r.get("goal") or ""),
                        "plan": str(r.get("plan") or ""),
                        "steps": r.get("steps") or 0,
                        "history": r.get("history") or []}
            if self.st.plan_mode != new_mode:
                self.st.plan_mode = new_mode
                self.dirty = True
        elif self.st.plan_mode:
            self.st.plan_mode = None
            self.dirty = True
        # [2026-10-26 修·用户实测「莫名其妙启动了一个计划还让我批准」]
        # 服务端已把 pending 收紧成「阶段=等批准 + 有计划正文」；这里再兜一层，
        # 旧服务端/第三方后端也不会弹出**空计划**面板（空面板里的 Enter 会被
        # 当成"批准"，用户一按回车就莫名跑了 /approve）。
        _plan_txt = str(r.get("plan") or "").strip()
        _phase = str(r.get("phase") or "")
        if (not r.get("pending") or not _plan_txt
                or (_phase and _phase != "awaiting_approval")):
            if self.st.plan_pending:
                self.st.plan_pending = None
                self.dirty = True
            return
        # [2026-11-07 · P2-15] 提问面板开着时不许再弹计划面板：两个面板都要
        # 「空输入框的 Enter」，共存时回车会落到计划上（误批准整份计划）。
        # 本轮先不弹；提问结束后下一轮轮询会自然补回来。
        if getattr(self.st, "ask", None):
            if self.st.plan_pending:
                self.st.plan_pending = None
                self.dirty = True
            return
        sig = (r.get("goal"), r.get("plan"), r.get("steps"))
        if getattr(self, "_plan_ignore", None) == sig:
            return
        if self.st.plan_pending:
            return
        self.st.plan_pending = {"goal": str(r.get("goal") or ""),
                                "plan": str(r.get("plan") or ""),
                                "steps": r.get("steps") or 0,
                                "sel": 0}
        self._notice("计划待批准（输入框为空时 Enter 批准 · Esc 收起）")
        self.dirty = True

    def _plan_action(self, approve):
        p = self.st.plan_pending or {}
        self._plan_ignore = (p.get("goal"), p.get("plan"), p.get("steps"))
        self.st.plan_pending = None
        self._notice("已批准，开始执行计划…" if approve else "已放弃该计划")
        # /approve /reject 由 CLI 命令层在本地进程执行（与 TUI 共用 mode_state）
        self._run_capture_async("/approve" if approve else "/reject")
        self.dirty = True

    def _poll_activity(self):
        """拉后台活动流（定时任务/子 agent）：完成/失败进对话，其余进 footer 与侧栏。

        与 CLI 的 session_loop._poll_activity 同一数据源 `/v1/activity?since=`；
        CLI 目前把前台显示关掉、只走通知栏，TUI 里至少要「看得见」。
        """
        if self.client is None or not self.st.connected:
            return
        try:
            r = self.client.activity(self._act_seq)
        except Exception:                                    # noqa: BLE001
            return
        if not isinstance(r, dict):
            return
        latest = r.get("latest")
        if latest is not None:
            try:
                self._act_seq = int(latest)
            except (TypeError, ValueError):
                pass
        items = r.get("items") or []
        if not items:
            return
        try:
            from ..activity import render_line
        except Exception:                                    # noqa: BLE001
            def render_line(e):
                return "%s %s" % (e.get("ts", ""), e.get("text", ""))
        acts = list(self._activity)[-20:]
        entries = list(getattr(self, "_activity_entries", []))[-20:]
        for it in items:
            if not isinstance(it, dict):
                continue
            line = render_line(it)
            acts.append(line)
            entries.append(it)
            kind = str(it.get("kind") or "")
            if kind in ("task_done", "task_error"):
                # 终态必须留痕（CLI 走通知栏；TUI 进对话区，可回看/复制）
                self.st.msgs.append(V.Msg("notice", line, ts=time.time()))
            else:
                self._hint(line[:90])
        self._activity = acts[-20:]
        self._activity_entries = entries[-20:]
        sd = dict(self.st.sidebar_data or {})
        sd["activity"] = list(self._activity)
        self.st.sidebar_data = sd
        self.dirty = True

