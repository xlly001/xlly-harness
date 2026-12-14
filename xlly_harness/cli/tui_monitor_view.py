# -*- coding: utf-8 -*-
"""多会话监控大屏的 TUI 接线（R97 模块D，第十一刀）。

为什么独立成 mixin
------------------
`tui_loop.py` 有行数棘轮（`tests/tui_module_split_test.py` 的 T3）。监控接线是
「命令 → 取/建总线 → 独占读键 → 退出还原」的一整簇，与主循环本身零耦合；
按项目既有拆分惯例（tui_jobs / tui_rewind / tui_diff），整段下沉到本模块，
主循环只留一行 `elif cmd == "monitor"`。

职责
----
1. `/monitor` 在 `CLI_NATIVE` 的登记（与 `/` 面板同源，只此一份）；
2. Tab/Shift+Tab 的前置拦截入口：`tui_keys.handle_key` 先探测 `_monitor_key`；
3. 真实 `core.event_bus.EventBus` 的取用/自建（跨线程走 `attach_threadsafe`）；
4. 进入/退出：`mount_monitor` 在 TUI 线程里**独占读键**，主循环本轮自然暂停。

本模块不 import `tui_loop`（禁止反向依赖）；状态机与纯渲染仍在 `tui_monitor.py`。
"""
from __future__ import annotations

import threading

from .tui_catalog import CLI_NATIVE

#: `/monitor` 登记在**唯一**的命令表上：`tui_commands` / `tui_dialogs` 与本模块
#: 拿到的是同一个 dict 对象，因此「`/` 面板可见」与「选中即分发」同时生效。
CLI_NATIVE.setdefault("/monitor", "monitor")
CLI_NATIVE.setdefault("/superagent", "superagent")


class MonitorViewMixin:
    """`/monitor` 的进入/退出与按键前置拦截。"""

    # 类级默认值：未进入监控时所有宿主都有确定取值，不必改 App.__init__。
    _monitor = None
    _monitor_active = False
    event_bus = None
    event_bus_loop = None
    _monitor_bus_thread = None
    #: `/superagent` 的驱动线程与最后一轮结果（测试/诊断可读；不参与渲染）
    _superagent_thread = None
    _superagent_hook = None
    _superagent_last = None

    #: 12fps 与 TUI 流式动画同档；回放 64 条让刚进入时立刻有历史而不是空白。
    _MONITOR_FPS = 12.0
    _MONITOR_REPLAY = 64

    def _run_native_alias(self, text):
        """在既有原生别名分发**之前**补认 `/monitor`，其余原样交回 CmdRunMixin。

        敲 `/monitor` 与从 `/` 面板选中走同一个 action；不另开分发路径，
        因此既有命令顺序逐字不变。
        """
        _head = str(text or "").strip().lower().split()
        if _head and _head[0] == "/monitor":
            self._run_ui_command("monitor")
            return True
        if _head and _head[0] == "/superagent":
            # 带参数的原样交给启动器：`/superagent -n 3` 与命令行同义。
            self._superagent_enter(str(text).strip().split()[1:])
            return True
        return super()._run_native_alias(text)

    def _monitor_ui_command(self, cmd):
        """`/monitor` 的界面命令分发（从 `tui_loop._run_ui_command` 的 elif 抽出，
        满足 D5.4「函数 ≤120 行」预算）。返回 True = 已消费。

        `/` 面板选中（`_command_chosen` → `_run_ui_command`）与直接敲命令
        （`_run_native_alias`）都汇到这里，行为与抽取前一致。
        """
        name = str(cmd or "")
        if name == "monitor":
            self._monitor_enter()
            return True
        if name == "superagent":
            self._superagent_enter([])
            return True
        return False

    def _monitor_key(self, k):
        """监控激活时抢在补全/架构循环之前处理 Tab/Shift+Tab（tui_keys 调用）。

        返回 True = 已消费。非激活状态恒 False —— 既有按键语义逐字不变。
        """
        mon = self._monitor
        if mon is None or not self._monitor_active:
            return False
        from .tui_monitor import _focus_body_rows, _normalize_key, _panel_height
        if k in ("tab", "\t", ("char", "\t")):
            name = "tab"
        else:
            name = _normalize_key(k)
        if name not in ("tab", "shift+tab", "backtab", "btab"):
            return False
        try:
            _cols, rows = self._size()
        except Exception:                                    # noqa: BLE001
            rows = 24
        mon.handle_key(name, panel_rows=_panel_height(mon.state, rows),
                       focus_rows=_focus_body_rows(mon.state, rows))
        self.dirty = True
        return True

    def _ensure_monitor_bus(self):
        """取/建监控用的真实事件总线，返回 ``(bus, loop)``。

        · 集成方已注入 `event_bus` + `event_bus_loop` → 直接用（同进程真总线）；
        · 否则自建：独立守护线程里跑一个 asyncio 循环并启动 EventBus。
          TUI 主循环是同步的，不能直接在 TUI 线程 `subscribe`（EventBus 要求
          运行中的循环），所以必须走 `attach_threadsafe`。总线实例挂到
          `self.event_bus`，本地工具 / 子 Agent / 服务端桥都能
          `self.event_bus.publish(ev)` 往里推真事件。
        """
        if self.event_bus is not None:
            self._bind_turn_events(self.event_bus)
            return self.event_bus, self.event_bus_loop
        _th = self._monitor_bus_thread
        if _th is not None and _th.is_alive():
            return self.event_bus, self.event_bus_loop
        import asyncio
        import threading as _threading

        from ..core.event_bus import EventBus

        ready = _threading.Event()
        box = {}

        def _run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            holder = {"bus": None}

            async def _boot():
                # EventBus.start() 内部 create_task，必须在**运行中的**循环里调；
                # 先建任务再 run_forever 是最短的合法顺序。
                try:
                    bus = EventBus(name="xlly-tui-monitor")
                    bus.start()
                except Exception as e:                       # noqa: BLE001
                    box["error"] = e
                    ready.set()
                    raise
                holder["bus"] = bus
                box["bus"], box["loop"] = bus, loop
                ready.set()

            loop.create_task(_boot())
            try:
                loop.run_forever()
            finally:
                bus = holder["bus"]
                if bus is not None:
                    try:
                        loop.run_until_complete(bus.aclose())
                    except Exception:                        # noqa: BLE001
                        pass
                loop.close()

        self._monitor_bus_thread = _threading.Thread(
            target=_run, name="xlly-tui-monitor-bus", daemon=True)
        self._monitor_bus_thread.start()
        if not ready.wait(3.0) or "bus" not in box:
            raise RuntimeError(box.get("error") or "event loop start timeout")
        self.event_bus = box["bus"]
        self.event_bus_loop = box["loop"]
        self._bind_turn_events(self.event_bus)
        return self.event_bus, self.event_bus_loop

    @staticmethod
    def _bind_turn_events(bus):
        """把总线绑给包顶层的 `turn_events`，主循环才有发布出口（S2）。

        绑定是幂等的；`turn_events.emit` 自身 fail-soft，因此这里失败也只是
        「大屏收不到回合事件」，不影响主循环跑。
        """
        try:
            from .. import turn_events as _te
            _te.bind(bus)
        except Exception:                                # noqa: BLE001
            pass

    def _monitor_enter(self):
        """进入三区监控大屏；返回即恢复主循环。

        为什么是阻塞调用：`mount_monitor` 在 TUI 线程里**独占读键**，主循环
        本轮停在 `_run_ui_command` 内，因此不可能与监控抢 stdin —— 这正是
        「进入时暂停主循环自身读键、退出后恢复」的实现方式。退出后在
        finally 里作废差分缓存并标脏，下一轮主循环整帧重绘。
        """
        from .tui_i18n import t
        from .tui_monitor import Monitor, mount_monitor

        try:
            bus, loop = self._ensure_monitor_bus()
        except Exception as e:                               # noqa: BLE001
            self._notice(t("monitor.error.bus", err=e))
            return
        mon = Monitor(fps=self._MONITOR_FPS)
        self._monitor = mon
        self._monitor_active = True
        try:
            mount_monitor(bus=bus, term=self.terminal_session or self.term,
                          loop=loop, fps=self._MONITOR_FPS, monitor=mon,
                          replay=self._MONITOR_REPLAY)
        except Exception as e:                               # noqa: BLE001
            self._notice(t("monitor.error.enter", err=e))
        finally:
            self._monitor_active = False
            self._monitor = None
            # 监控帧绕过了 App 的差分缓存：置空尺寸记录，让下一轮
            # _check_resize 走 invalidate，避免退出后残留监控画面/旧行宽。
            self._last_size = None
            self.dirty = True
        if mon.subscribe_error:
            self._notice(t("monitor.error.subscribe", err=mon.subscribe_error))

    # ── `/superagent`：起会话 + 就地挂大屏 + 就地审批 ──────────────

    def _superagent_enter(self, argv):
        """在**当前终端**跑并发会话，并用既有监控大屏看进度/做审批。

        与 `/monitor` 的区别：本方法自己起运行时（独立驱动线程 + 独立
        事件总线），大屏退出后立刻收尾：未完成的会话由 ``aclose`` 取消并
        落快照（可恢复），驱动线程 join 掉，读键权自然回到主循环。

        TUI 内默认**纯人工审批**（``--auto-approve`` 显式给出时才自动放行）；
        多个待审批会话按「焦点优先，否则最早」的顺序逐个处理，底部提示会
        显示待审批数量，连按 a/r 即可清空队列。
        """
        from . import superagent_cmd as SC
        from .tui_i18n import t

        try:
            opts = SC._parse_argv(list(argv or []))
        except (ValueError, TypeError) as exc:
            self._notice(str(exc))
            return
        if opts == "help":
            for line in SC.USAGE.splitlines():
                self._notice(line)
            return
        mount = bool(opts.get("tui", True))
        if not opts.get("auto_approve_set"):
            # 挂大屏 → 纯人工（a/r）；--no-tui → 沿用文本模式默认 3 秒自动同意。
            opts["auto_approve"] = -1.0 if mount else 3.0
        hook = {
            "ready": threading.Event(), "done": threading.Event(),
            "stop": threading.Event(), "hold_open": mount,
            "rc": 1, "summary": {}, "stats": {}, "approvals": [],
            "out_file": "", "error": "", "runtime": None, "loop": None,
        }
        buffer = SC._LineBuffer()
        thread = threading.Thread(target=SC._worker,
                                  args=(opts, None, hook, buffer.push),
                                  name="xlly-superagent-tui", daemon=True)
        self._superagent_thread = thread
        self._superagent_hook = hook
        thread.start()
        try:
            if not hook["ready"].wait(15.0):
                self._notice(t("superagent.tui.failed",
                               err=hook.get("error") or "timeout"))
                return
            runtime, loop = hook["runtime"], hook["loop"]
            if not mount:
                # `/superagent --no-tui`：在 TUI 内也尊重「纯文本」语义，
                # 不挂大屏，等整轮结束再把事件回放与汇总贴回对话区。
                hook["done"].wait(opts["duration"] + 5.0)
            mon = self._make_superagent_monitor(hook) if mount else None
            if mon is not None:
                mon.state.approval_keys = True
            self._monitor = mon
            self._monitor_active = mon is not None
            try:
                if mon is not None:
                    self._mount_superagent(mon, runtime.bus, loop)
            except Exception as e:                           # noqa: BLE001
                self._notice(t("superagent.tui.mount_failed", err=e))
            finally:
                self._monitor_active = False
                self._monitor = None
                self._last_size = None
                self.dirty = True
        finally:
            # q 退出大屏后驱动线程可能仍在等会话：置位 stop 让它立刻收尾。
            hook["stop"].set()
            thread.join(15.0)

        self._superagent_last = {
            "rc": hook.get("rc", 1),
            "summary": hook.get("summary") or {},
            "approvals": list(hook.get("approvals") or []),
            "out_file": hook.get("out_file", ""),
            "error": hook.get("error", ""),
            "thread_alive": thread.is_alive(),
            "snapshot_dir": (hook.get("summary") or {}).get("snapshot_dir", ""),
            "focus_log": list(hook.get("focus_log") or []),
        }
        replay = buffer if hook.get("rc") else None
        for line in SC.summary_lines(hook, opts, replay):
            self._notice(line)
        if self._superagent_last["thread_alive"]:
            self._notice(t("superagent.tui.failed", err="thread still alive"))

    def _mount_superagent(self, mon, bus, loop):
        """把运行时总线挂到当前终端；只做 I/O，不做状态迁移。"""
        from .tui_monitor import mount_monitor

        mount_monitor(bus=bus, term=self.terminal_session or self.term,
                      loop=loop, fps=self._MONITOR_FPS, monitor=mon,
                      replay=self._MONITOR_REPLAY)

    def _make_superagent_monitor(self, hook):
        """监控子类：在 mount_monitor 的通用按键之前拦下 a / r。

        为什么用子类而不是包终端：`mount_monitor` 只认 ``read_event`` 和
        ``handle_key``，子类能拿到**已经归一化**的键与最新 ``state``，
        不会和 q/Esc/Tab 的既有语义打架。
        """
        from .tui_monitor import Monitor, _get, _normalize_key

        owner = self

        class _SuperagentMonitor(Monitor):
            def _enqueue_event(self, ev):
                # 运行时自身会发一条 session_id="runtime" 的状态事件（表示
                # 内核已启动）。它不是会话，混进任务面板会变成「第 4 个
                # 会话」并抢走默认焦点，所以这里直接丢弃。
                if str(_get(ev, "session_id", "") or "") == "runtime":
                    return None
                return super()._enqueue_event(ev)

            def handle_key(self, key, panel_rows=None, focus_rows=None):
                name = _normalize_key(key)
                if name in ("a", "r"):
                    owner._superagent_decide(hook, self, name == "a")
                    return True
                before = int(self.state.focus or 0)
                # [2026-11-13 P0-3] 必须转发 focus_rows：mount_monitor 会带
                # 两个行数调用，旧签名只收 panel_rows，一挂载就 TypeError，
                # 大屏只出 1 帧即被判「挂载失败」。
                used = super().handle_key(key, panel_rows=panel_rows,
                                         focus_rows=focus_rows)
                after = int(self.state.focus or 0)
                if used and after != before:
                    # 只记录「真的换了焦点」的按键，供测试断言画面与焦点同步。
                    hook.setdefault("focus_log", []).append(
                        {"key": name, "from": before, "to": after})
                return used

        return _SuperagentMonitor(fps=self._MONITOR_FPS)

    def _superagent_decide(self, hook, mon, approved):
        """把 a/r 决策回灌到运行时；焦点会话优先，否则处理最早待审批的会话。

        多会话并发时可能同时挂着多条审批：我们选「队列逐个处理」而不是
        「只处理焦点、其余必须切过去」。理由是大屏的焦点还承担查看事件流的
        职责，强制切换会让「先看完 SA-01 的现场再决定 SA-00」变得别扭；
        队列语义允许连续按 a/r 清空，且底层提示会显示剩余数量。
        """
        from .tui_i18n import t
        from .tui_monitor import _as_int

        state = mon.state
        pending = [
            sid for sid in state.order
            if _as_int(getattr(state.sessions.get(sid),
                              "pending_approvals", 0), 0) > 0
        ]
        if not pending:
            self._notice(t("superagent.approval.none"))
            return False
        focus_sid = ""
        if state.order and 0 <= int(state.focus or 0) < len(state.order):
            focus_sid = state.order[int(state.focus)]
        sid = focus_sid if focus_sid in pending else pending[0]
        runtime, loop = hook.get("runtime"), hook.get("loop")
        if runtime is None or loop is None or loop.is_closed():
            self._notice(t("superagent.approval.none"))
            return False
        try:
            loop.call_soon_threadsafe(runtime.approve, sid, bool(approved))
        except RuntimeError:
            self._notice(t("superagent.approval.none"))
            return False
        hook.setdefault("approvals", []).append(
            {"session_id": sid, "source": "tui", "approved": bool(approved)})
        self.dirty = True
        return True
