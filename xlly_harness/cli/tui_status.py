# -*- coding: utf-8 -*-
"""TUI 服务端状态投影：轮询 /v1/status 与侧栏数据，映射进 st。

[2026-10-22 · 路线图 0.35「TUI 拆模块」第二刀]
从 `tui_loop.py` 迁出（先搬后改：行为零变更）。
这里只做「服务端状态 -> 界面状态」的投影，不画像素；渲染仍在 `tui_app.py`。

依赖约定：方法跑在 `tui_loop.App` 上，`self.st / client / term /
_notice / _cfg_get / _ctx_warned / _sidebar_user / dirty` 均由 App 提供。
本模块不反向 import tui_loop。
"""
from __future__ import annotations

from . import tui_app as V
from .ui_spec import theme_names
#: [2026-11-08 C-02/C-03 修] 回读钳制必须与设置页同一口径（见 tui_state 常量）。
from .tui_state import (LEADER_TIMEOUT_MAX, LEADER_TIMEOUT_MIN,
                        SCROLL_SPEED_MAX, SCROLL_SPEED_MIN)
#: [2026-11-15 修·工具输出过长] 折叠阈值上下限与渲染层同源（tui_toolcard）。
from .tui_toolcard import TOOL_PREVIEW_MAX, TOOL_PREVIEW_MIN


def _sync_preview_caps(st, ui):
    """折叠阈值从配置同步（设置面板可改）。

    上下限与渲染层共用同一组常量；非法值保留原默认、不静默写坏。
    """
    for k in ("tool_preview_lines", "tool_preview_lines_cmd"):
        if k not in ui:
            continue
        try:
            v = int(ui.get(k))
        except (TypeError, ValueError):
            continue
        setattr(st, k, max(TOOL_PREVIEW_MIN, min(TOOL_PREVIEW_MAX, v)))


class StatusMixin:
    """refresh_status / refresh_sidebar：把服务端状态同步到界面状态。"""

    def refresh_status(self):
        if self.client is None:
            return
        try:
            d = self.client.status(retries=0)
        except Exception:                                    # noqa: BLE001
            return
        if isinstance(d, dict) and not d.get("error"):
            st = self.st
            # [2026-11-10 修·启动器报「后端不可达」] 状态能拿到就说明后端是通的，
            # 必须把 connected 置回 True。原来这里不置位，于是首连一旦超时
            # （冷启动被 8 秒窗口漏掉），即使后端随后就绪，底栏也会**永久**
            # 停在「未连接后端」，只能靠用户按 Ctrl+X R 手动重试。
            st.connected = True
            st.model = str(d.get("model") or st.model)
            st.session = str(d.get("session") or st.session)
            st.workspace = str(d.get("workspace") or st.workspace or "default")
            ctx = d.get("ctx") or {}
            if isinstance(ctx, dict) and ctx:
                _refresh_status_ctx(self, st, ctx)
            tok = d.get("tokens") or {}
            if isinstance(tok, dict) and tok:
                st.tokens.setdefault("prompt", int(tok.get("prompt") or 0))
            # [2026-11-03 UI/项目对齐] 新增运行时快照（并发排队/工具缓存/主动闸门/
            # 看门狗）直接挂到界面状态：footer 徽标与 /statusline 占位符都用它。
            rt = d.get("runtime") or {}
            if isinstance(rt, dict) and rt:
                st.runtime = rt
            _refresh_status_cfg(self, st)

    def refresh_now(self, reload_cfg=True):
        """配置写完后立刻同步界面状态（不再等下一次 5 秒轮询）。

        [2026-10-26 用户反馈「保存的配置过了好长时间才生效」] 根因：配置其实
        **当场就写进去了**（`_config_set` → POST /v1/web/config/set → 服务端
        `config.apply` + `llm.client.reset`），但 TUI 的界面状态（主题/侧栏/
        模型档位/思考档位/权限…）唯一来源是 `refresh_status()`，而它只在主循环
        「每 5 秒」的 `_refresh_periodic` 里跑 —— 写完要等下一个 5 秒周期，
        观感就是「改了没反应 / 过很久才生效」。

        `reload_cfg=True`：先丢弃本地配置快照再取，保证拉到新值；
        `reload_cfg=False`：沿用内存里的配置快照（设置面板写入用这条 ——
        面板自己刚算出的值才是权威，回读服务端可能撞上 POST/GET 的时序差，
        反把新值刷回旧的）。
        失败静默：后台轮询仍是兜底，不因这次同步失败而卡住设置页。
        """
        if reload_cfg:
            self._cfg = None
        try:
            self.refresh_status()
        except Exception:                                    # noqa: BLE001
            return
        self.dirty = True

    def notify_on_done(self):
        """`notify.on_done`：回合**正常完成**时是否提醒（默认开）。

        [2026-10-26 用户反馈「设置是空壳」] 这个键此前是死键（DEFAULTS 登记、
        从界面摘掉、零消费者）。语义定为「正常完成也提醒」，出错/等待回答
        不受它影响。放在本模块而非 tui_loop，是因为这里专管「配置 → 界面
        行为」的读取，也避免把巨石文件行数再顶穿棘轮。
        """
        try:
            return (self._cfg_get().get("notify") or {}).get("on_done", True) \
                is not False
        except Exception:                                    # noqa: BLE001
            return True

    def refresh_sidebar(self):
        """侧栏开着时拉一次：计划 / 任务 / 队列（只读，失败静默）。"""
        st = self.st
        if not st.sidebar or self.client is None:
            return
        def _dict(getter):
            try:
                r = getter()
            except Exception:                                # noqa: BLE001
                return {}
            return r if isinstance(r, dict) else {}

        plan = _dict(lambda: self.client.plan_pending(timeout=8))
        tasks = _dict(lambda: self.client.tasks())
        queue = _dict(lambda: self.client.queue())
        st.sidebar_data = {
            "plan": plan,
            "tasks": tasks.get("tasks") or [],
            "queue": queue.get("tasks") or [],
            "dsh": _dsh_sessions_cached(),
            "dsh_recent": _dsh_recent_cached(),
        }
        self.dirty = True

    def _open_statusline(self):
        """自定义 footer：把光标放到 /statusline 后让用户继续输入模板。

        [2026-10-27 G1] 从 tui_loop 迁入，为 `/diff` 的分发/面板钩子
        抵消行数（行为零变更）。
        """
        cur = str(getattr(self.st, "statusline", "") or "")
        self._notice("footer 模板：%s · 用法 /statusline {model} · {ctx_pct}%%"
                     "（reset 恢复默认）" % (cur or "默认"))
        self.st.composer = "/statusline "
        self.st.cur = len(self.st.composer)
        self.dirty = True


_DSH_RECENT = {"t": 0.0, "rows": []}


def _dsh_recent_cached(ttl=10.0):
    """TUI 右栏「最近预览」——复用 CLI 的预览历史（XLLY 数据根），10s 缓存。"""
    import time as _time
    now = _time.time()
    if now - float(_DSH_RECENT.get("t") or 0) < ttl:
        return _DSH_RECENT.get("rows") or []
    rows = []
    try:
        from . import dsh_cmds as _dc
        rows = list(_dc.load_preview_history())[:3]
    except Exception:                                        # noqa: BLE001
        rows = []
    _DSH_RECENT["t"] = now
    _DSH_RECENT["rows"] = rows
    return rows


_DSH_CACHE = {"t": 0.0, "rows": []}


def _dsh_sessions_cached(ttl=8.0):
    """DSH 官方会话（给右栏「DSH 官方」分组）——8 秒缓存，避免每帧扫盘。"""
    import time as _time
    now = _time.time()
    if now - float(_DSH_CACHE.get("t") or 0) < ttl:
        return _DSH_CACHE.get("rows") or []
    rows = []
    try:
        from . import dsh_cmds as _dc
        rows = list(_dc._sessions(_dc._home()))[:6]
    except Exception:                                        # noqa: BLE001
        rows = []
    _DSH_CACHE["t"] = now
    _DSH_CACHE["rows"] = rows
    return rows


def _refresh_status_ctx(self, st, ctx):
    # [2026-10-31 用户「上下文明细没同步到进度条」] 历史字符优先取
    # 服务端实测的 `history`（旧服务端没有该字段时退回 `chars`）：
    # footer 的「已用 = 历史 + 固定开销」必须和明细面板同一个数。
    st.ctx_chars = int(ctx.get("history") or ctx.get("chars") or 0)
    try:
        st.ctx_ratio = float(ctx.get("ratio") or 0.0)
    except (TypeError, ValueError):
        st.ctx_ratio = 0.0
    # [2026-10-31] 上下文明细（预算/固定开销/模型窗口）：footer 进度条
    # 与「上下文」面板共用这一份投影，别在渲染层再估一遍。
    st.ctx_budget = int(ctx.get("budget") or 0)
    st.ctx_system = int(ctx.get("system") or 0)
    st.ctx_tools = int(ctx.get("tools") or 0)
    st.ctx_window = int(ctx.get("window") or 0)
    st.ctx_source = str(ctx.get("budget_source") or "")
    # [2026-10-31] 按角色拆分的历史消息字符数
    st.ctx_hist_user = int(ctx.get("hist_user") or 0)
    st.ctx_hist_assistant = int(ctx.get("hist_assistant") or 0)
    st.ctx_hist_tool = int(ctx.get("hist_tool") or 0)
    st.ctx_hist_reasoning = int(ctx.get("hist_reasoning") or 0)
    # 接近上限提醒一次（自动压缩由服务端 agent 触发；这里提前告知）
    if st.ctx_ratio >= 80 and not self._ctx_warned:
        self._ctx_warned = True
        self._notice("上下文已用 %.0f%%；接近上限会自动压缩，"
                     "也可现在用 /compact" % st.ctx_ratio)
    elif st.ctx_ratio < 70:
        self._ctx_warned = False


def _refresh_status_cfg(self, st):
    # CLI /params 能看到的状态，TUI composer 状态行也显示
    try:
        cfg = self._cfg_get()
        perm = cfg.get("permission") if isinstance(
            cfg.get("permission"), dict) else {}
        # [2026-10-26 真机实测] 默认配置里没写 permission.level 时，
        # 这里原来置空 -> composer 状态行的「权限」按钮整个消失，
        # 用户看不到也点不到。与 _open_slash/_cycle_permission 的
        # 「缺省 = auto」保持一致。
        st.permission = str(perm.get("level") or "auto")
        agent = cfg.get("agent") if isinstance(
            cfg.get("agent"), dict) else {}
        st.arch = str(agent.get("architecture") or "xlly")
        ui = cfg.get("ui") if isinstance(cfg.get("ui"), dict) else {}
        vim = bool(ui.get("vim_mode", False))
        if vim != bool(st.vim_mode):
            st.vim_mode = vim
            st.vim_normal = vim
        st.statusline = str(ui.get("statusline") or "")
        st.preset = str(cfg.get("current_preset") or st.preset or "")
        _mp = cfg.get("model_params") if isinstance(
            cfg.get("model_params"), dict) else {}
        st.effort = str(_mp.get("effort") or st.effort or "")
        _am = str(ui.get("agent_mode") or "")
        if _am in V.MODE_ORDER:
            st.agent_mode = _am
            # [2026-10-26 审计] 配置里就是「计划」时，重启后必须把只读
            # 闸门补同步一次：原来这里只改界面标签，后端闸门是关的，
            # 界面写「计划中」、写文件却照常成功。
            # 只补「开」不补「关」：自动关会清掉别的进程 /plan 的待批准计划。
            if (_am == "plan" and st.connected
                    and not getattr(self, "_readonly_synced", False)):
                # [2026-10-26 修·防刷屏] 只尝试一次：失败时
                # `_sync_readonly_mode` 已经给过 notice，若这里把标记
                # 留在 False，每 5 秒刷新就会重复提示一遍。
                self._readonly_synced = True
                self._sync_readonly_mode(_am)
        if "bell" in ui:
            st.bell = bool(ui.get("bell"))
        if "notify" in ui:
            st.notify = bool(ui.get("notify"))
        _theme = str(ui.get("theme") or "")
        # [2026-10-20] 主题名以 ui_spec.THEMES 为单一事实源（原写死
        # ("dark","light")，与 ui_spec 各一份会跑偏）。每次都同步
        # set_theme，保证 theme_name() 反映的就是当前生效主题。
        try:
            _theme_ok = _theme in theme_names()
        except Exception:                        # noqa: BLE001
            _theme_ok = _theme in ("dark", "light")
        if _theme_ok:
            _theme_changed = _theme != st.theme
            st.theme = _theme
            try:
                V.U.set_theme(_theme)
            except Exception:                    # noqa: BLE001
                pass
            if _theme_changed:
                st._line_cache.clear()
        if "mouse" in ui and bool(ui.get("mouse")) != bool(st.mouse):
            st.mouse = bool(ui.get("mouse"))
            fn = getattr(self.term, "set_mouse", None)
            if callable(fn):
                try:
                    fn(st.mouse)
                except Exception:                # noqa: BLE001
                    pass
        _cursor = str(ui.get("cursor_style") or "")
        if (_cursor in ("block", "underline", "bar")
                and _cursor != st.cursor_style):
            st.cursor_style = _cursor
            fn = getattr(self.term, "set_cursor_style", None)
            if callable(fn):
                try:
                    fn(_cursor, st.cursor_blink)
                except Exception:                # noqa: BLE001
                    pass
        if "cursor_blink" in ui:
            st.cursor_blink = bool(ui.get("cursor_blink"))
            fn = getattr(self.term, "set_cursor_style", None)
            if callable(fn):
                try:
                    fn(st.cursor_style, st.cursor_blink)
                except Exception:                # noqa: BLE001
                    pass
        for _k in ("show_ts", "show_thinking", "show_tool_detail"):
            if _k in ui:
                setattr(st, _k, bool(ui.get(_k)))
        # [2026-11-15 修·工具输出过长] 折叠阈值从配置同步（设置面板可改）。
        _sync_preview_caps(st, ui)
        if "sidebar" in ui:
            st.sidebar = bool(ui.get("sidebar"))
            self._sidebar_user = True
        try:
            # [C-02] 上限必须与设置页的 RANGES 一致（1..50）：原来这里写死 20，
            # 用户把滚轮速度设成 21–50 后每 5 秒轮询就被静默改回 20。
            if int(ui.get("scroll_speed") or 0) > 0:
                st.scroll_speed = max(
                    SCROLL_SPEED_MIN,
                    min(SCROLL_SPEED_MAX, int(ui["scroll_speed"])))
        except (TypeError, ValueError):
            pass
        if "scroll_accel" in ui:
            st.scroll_accel = bool(ui.get("scroll_accel"))
        try:
            # [C-03 口径] 合法范围与设置页一致（0.1..30）：原来只认 0.5..10，
            # 把 0.1/20/30 这类用户显式选过的值无声丢弃。
            _lt = float(ui.get("leader_timeout") or 0)
            if LEADER_TIMEOUT_MIN <= _lt <= LEADER_TIMEOUT_MAX:
                st.leader_timeout = _lt
        except (TypeError, ValueError):
            pass
        st._line_cache.clear()
    except Exception:                            # noqa: BLE001
        pass
