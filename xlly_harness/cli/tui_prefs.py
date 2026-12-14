# -*- coding: utf-8 -*-
"""TUI 外观/运行档位簇：主题、Agent 模式、预设、思考档位、Agent 架构。

[2026-10-27 · 0.44.2 第十八刀] 从 `cli/tui_loop.py` 整段迁出，行为逐字不变：
  `_open_themes` / `_cycle_theme` / `_cycle_mode` / `_set_mode` /
  `_open_modes` / `_meta_action` / `_open_presets` / `_cycle_effort` /
  `_cycle_arch`。

这一簇是「composer 状态行 + 快捷键的档位切换」：主题（TUI 观感）、Agent 模式
（build/plan/goal/chat）、预设、思考档位、Agent 架构。它们共享同一个形态：
读当前值 → 算下一个/列候选 → 写配置（`_config_set`）→ `_notice` + 标脏。
留在 `tui_loop` 里只会和键分发、提交、会话操作混成一屏。

依赖说明（为什么可以直接顶层导入 `META_ACTIONS`）：
  [2026-10-27 第十八刀后补] 它原先住在 `tui_loop`，只能延迟导入；但延迟导入
  会被 `no_new_cycles_test` 统计成 `tui_loop ↔ tui_prefs` 的 import 环。
  现已下沉到纯数据模块 `cli/tui_catalog.py`，与 `tui_loop` 各自单向引用。
  其余依赖（`theme_names` / `theme_name` / `ARCH_NAMES` / `time`）都来自叶子模块。
"""
from __future__ import annotations

import time

from . import tui_app as V
from .ui_spec import theme_name, theme_names
from .tui_settings import ARCH_NAMES
from .tui_catalog import META_ACTIONS


class PrefsMixin:
    """主题/模式/预设/思考档位/架构的切换与列表。"""

    def _open_themes(self):
        """主题列表（opencode theme_list）：选择后立即切换并写配置。"""
        # [2026-10-20] 列表与"当前"都走 ui_spec（单一事实源），不再写死 dark/light。
        try:
            names = list(theme_names())
            cur = str(theme_name() or getattr(self.st, "theme", "dark"))
        except Exception:                                        # noqa: BLE001
            names = ["dark", "light"]
            cur = str(getattr(self.st, "theme", "dark"))
        items = [{"label": n.capitalize(), "note": "当前" if n == cur else "",
                  "_theme": n} for n in names]
        self.st.dialog = {"kind": "themes", "title": "主题",
                          "items": items, "all": list(items),
                          "sel": next((i for i, it in enumerate(items)
                                       if it["_theme"] == cur), 0),
                          "filter": "", "hint": "Enter 切换 · Esc 关闭"}
        self.dirty = True

    def _cycle_theme(self):
        try:
            order = list(theme_names()) or ["dark", "light"]
        except Exception:                                        # noqa: BLE001
            order = ["dark", "light"]
        cur = str(getattr(self.st, "theme", "dark"))
        try:
            idx = order.index(cur)
        except ValueError:
            idx = -1
        nxt = order[(idx + 1) % len(order)]
        self.st.theme = nxt
        try:
            V.U.set_theme(nxt)
        except Exception:                                    # noqa: BLE001
            pass
        self.st._line_cache.clear()
        self._notice("主题：%s" % nxt)
        self._config_set("ui.theme", nxt)
        self.dirty = True

    def _cycle_mode(self):
        """Tab：循环 Agent 模式 build → plan → goal → chat。"""
        cur = str(getattr(self.st, "agent_mode", "build") or "build")
        order = list(V.MODE_ORDER)
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order \
            else order[0]
        self._set_mode(nxt)

    def _set_mode(self, mode):
        mode = str(mode or "build")
        if mode not in V.MODE_ORDER:
            return
        self.st.agent_mode = mode
        self._readonly_synced = True
        self._sync_readonly_mode(mode)   # 计划模式要真落到工具闸门上
        # 切模式不打印成功提示；但写入失败必须说，否则重启回默认值。
        if not self._config_set("ui.agent_mode", mode, quiet=True):
            self._notice("模式已切到 %s，但写入配置失败；重启后会回到默认"
                         % V.mode_label(mode))
        self.dirty = True

    def _open_modes(self):
        notes = {"build": "直接执行/改代码", "plan": "先出计划，等批准",
                 "goal": "服务端目标引擎，不达目标不停",
                 "chat": "普通对话"}
        items = [{"label": V.MODE_LABELS[m], "note": notes.get(m, ""),
                  "_mode": m} for m in V.MODE_ORDER]
        self.st.dialog = {"kind": "modes", "title": "Agent 模式",
                          "items": items, "all": list(items),
                          "sel": next((i for i, it in enumerate(items)
                                       if it["_mode"] == self.st.agent_mode), 0),
                          "filter": "", "hint": "Enter 切换 · Esc 关闭"}
        self.dirty = True

    def _meta_action(self, action):
        action = str(action or "")
        fn = getattr(self, META_ACTIONS.get(action), None)
        if fn is not None:
            fn()
            return
        if action == "reconnect":
            self.st.connected = False
            self._start_connect()
            self._notice("正在重连后端…")

    def _open_presets(self):
        """输入框内「预设」按钮：向上弹窗列出服务端预设并应用。

        [2026-10-21 用户反馈] 以前开的是全屏对话框；预设只有几项，按按钮
        宽度向上弹一个就够（与 opencode 的按钮弹窗同款）。
        """
        if self.client is None:
            self._notice("后端未连接，读不到预设")
            return
        try:
            r = self.client.web_presets()
            rows = r.get("presets") if isinstance(r, dict) else []
        except Exception as e:                               # noqa: BLE001
            self._notice("读取预设失败：%s" % e)
            return
        items = []
        for it in rows or []:
            if not isinstance(it, dict):
                continue
            name = str(it.get("name") or it.get("id") or "")
            if not name:
                continue
            items.append({"label": str(it.get("label") or name),
                          "_preset": name, "_v": name})
        if not items:
            self._notice("没有可用预设")
            return
        cur = str(getattr(self.st, "preset", "") or "")
        sel = next((i for i, x in enumerate(items) if x["_preset"] == cur), 0)
        x0, w = self._meta_button_geo("preset")
        self._open_popup("preset", "选择预设", items, anchor=x0, min_w=w,
                         sel=sel)

    def _cycle_effort(self):
        """输入框内「思考」按钮：低→中→高→最高→默认 循环。"""
        order = ["low", "medium", "high", "max", ""]
        cur = str(getattr(self.st, "effort", "") or "").strip().lower()
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "low"
        if not self._config_set("model_params.effort", nxt):
            self._notice("切换思考档位失败")
            return
        self.st.effort = nxt
        self.st.status_chip = "思考:%s" % ({"low": "低", "medium": "中",
                                            "high": "高", "max": "最高",
                                            "": "默认"}.get(nxt, nxt))
        self.st.status_chip_until = time.time() + 1.8
        self.dirty = True

    def _cycle_arch(self):
        """Shift+Tab：循环 Agent 架构（写 agent.architecture，opencode Tab=agent 循环的对应）。"""
        cur = str(self._cfg_val("agent.architecture") or "xlly")
        try:
            idx = ARCH_NAMES.index(cur)
        except ValueError:
            idx = -1
        nxt = ARCH_NAMES[(idx + 1) % len(ARCH_NAMES)]
        if self._config_set("agent.architecture", nxt):
            self.st.arch = nxt
            self._notice("Agent 架构 → %s（Tab / Shift+Tab 循环）" % nxt)
            self.dirty = True
