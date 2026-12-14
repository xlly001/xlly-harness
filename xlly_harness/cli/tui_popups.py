# -*- coding: utf-8 -*-
"""TUI 底部按钮与小弹窗簇：按钮焦点、弹层导航/命中、档位应用。

[2026-10-27 · 0.44.2 第二十刀] 从 `cli/tui_loop.py` 整段迁出，行为逐字不变：
  `_focus_buttons` / `_button_count` / `_meta_button_geo` / `_open_popup` /
  `_popup_key` / `_popup_hover` / `_popup_mouse` / `_popup_select` /
  `_open_effort_popup` / `_apply_effort` / `_apply_preset` / `_apply_permission` /
  `_focusable_now` / `_blur_buttons`。

这一簇自成一类：composer 状态行上的 meta 按钮（模式/模型/预设/思考/权限/架构）
与底部文字按钮共用一套「焦点序号 + 贴着按钮向上弹一个小窗」的交互。
弹层只读写 `self.st.popup` / `self.st.button_focus`，命中几何全部来自 `V`
（`popup_hit_map` / `popup_esc_rect` / `focusable_buttons`），应用动作再经
`self._config_set` / `self.client` 落到配置或服务端；不参与主循环的按键状态机
（按键入口仍由 `handle_key` 分发到 `_popup_key`）。

依赖说明：顶层只需 `time`（状态 chip 的 1.8 秒过期）与 `V`（ui_spec 渲染契约）。
"""
from __future__ import annotations

import time

from . import tui_app as V
from .tui_state import SEL_SRC_KEYS


class PopupsMixin:
    """按钮焦点、弹层几何/导航、思考/预设/权限档位应用。"""

    def _focus_buttons(self, idx=0):
        st = self.st
        n = self._button_count()
        st.button_focus = max(0, min(n - 1, int(idx)))
        st.composer_sel_src = SEL_SRC_KEYS      # [P0-1b] 键盘进入底部按钮条
        self._hint("←→ 切换按钮 · Enter 执行 · ↑ 回输入框")
        self.dirty = True

    def _button_count(self):
        """可键盘聚焦的底部按钮数（meta 左侧段 + quick 右侧，统一循环）。"""
        try:
            cols, _rows = self._size()
        except Exception:                                # noqa: BLE001
            cols = 100
        try:
            bc = V.body_cols(self.st, cols)
            n = len(V.focusable_buttons(self.st, V.content_width(bc)))
        except Exception:                                # noqa: BLE001
            n = len(V.QUICK_BUTTONS)
        return max(1, n)

    # ── 按钮上方的小弹窗（预设 / 思考 / 权限档位） ──────────────────────
    # [2026-10-21 用户反馈] 底部「预设 / 思考」要向上弹窗、按按钮宽度；
    # 「权限」这类只有 3 项档位的也不用全屏对话框。

    def _meta_button_geo(self, action):
        """composer 状态行上某个 meta 按钮的位置（内容区 x0 与宽度）。"""
        try:
            cols, _rows = self._size()
            bc = V.body_cols(self.st, cols)
            for act, x0, x1 in V.composer_meta_spans(self.st,
                                                     V.content_width(bc)):
                if str(act) == str(action):
                    return int(x0), max(6, int(x1) - int(x0) + 1)
        except Exception:                                # noqa: BLE001
            pass
        return 0, 10

    def _open_popup(self, kind, title, items, anchor=0, min_w=10, sel=0):
        self.st.popup = {"kind": str(kind), "title": title,
                         "items": list(items), "sel": max(0, int(sel)),
                         "anchor": int(anchor), "min_w": int(min_w)}
        self.dirty = True

    def _popup_key(self, k):
        """小弹窗的键盘处理；返回 True = 事件已消费。"""
        p = self.st.popup or {}
        items = list(p.get("items") or [])
        n = len(items)
        if n == 0:
            # [2026-10-26 修] 空弹层被 Esc 关掉时也必须算「已消费」：原来返回
            # False，handle_key 会继续往下走把设置面板一起关掉 —— 一次 Esc
            # 关两层，用户看到的就是「二级页直接掉回对话」。
            self.st.popup = None
            self._choice_apply = None
            self.dirty = True
            return k in ("esc",)
        if k in ("esc",):
            self.st.popup = None
            # [2026-10-26 审计] 取消选择必须把挂起的回调一起清掉：原来 Esc
            # 只关弹窗、`_choice_apply` 仍留着，后续任何 kind=choice 的
            # 选择路径会误用上一次的 apply，做出用户没选过的动作。
            self._choice_apply = None
            self.dirty = True
            return True
        if k in ("wheel_up", "wheel_down"):
            # 滚轮只翻页，选中仍由鼠标/方向键决定。
            cols, rows = self._size()
            cur = int(p.get("_view_start") or p.get("scroll") or 0)
            nv = max(0, cur + (-3 if k == "wheel_up" else 3))
            p["scroll"] = nv
            p["_view_start"] = nv
            self.dirty = True
            return True
        if k == "enter":
            idx = max(0, min(n - 1, int(p.get("sel") or 0)))
            self.st.popup = None
            self._popup_select(str(p.get("kind") or ""), items[idx])
            self.dirty = True
            return True
        if k in ("up", "down", "pgup", "pgdn", "ctrl+up", "ctrl+down"):
            step = 1 if k in ("up", "down") else 10
            cur = max(0, min(n - 1, int(p.get("sel") or 0)))
            nxt = cur + (-step if k in ("up", "pgup", "ctrl+up") else step)
            p["sel"] = max(0, min(n - 1, nxt))
            p.pop("scroll", None)
            self.dirty = True
            return True
        # 其他键（打字/Tab 等）：关掉弹窗，让字符走正常输入
        self.st.popup = None
        self.dirty = True
        return False

    def _popup_hover(self, x, y):
        """弹窗悬停：指到哪一项，哪一项就是橙色选中行。"""
        try:
            cols, rows = self._size()
            hit = V.popup_hit_map(self.st, cols, rows).at(x, y)
        except Exception:                                # noqa: BLE001
            return
        if hit is None:
            return
        idx = int(hit.action)
        p = self.st.popup or {}
        if int(p.get("sel", -1) or -1) != idx:
            p["sel"] = idx
            self.dirty = True

    def _popup_mouse(self, x, y):
        """点击小弹窗：命中条目即选中应用，点外面只关闭（吞掉这次点击）。"""
        st = self.st
        try:
            cols, rows = self._size()
        except Exception:                                # noqa: BLE001
            cols, rows = 100, 30
        p = st.popup or {}
        items = list(p.get("items") or [])
        # 标题栏的「Esc」按钮：走键盘 Esc 同一条路径
        rc = V.popup_esc_rect(st, cols, rows)
        if (rc and rc[0] <= int(x) <= rc[2]
                and rc[1] <= int(y) <= rc[3]):
            self.handle_key("esc")
            return
        hit = V.popup_hit_map(st, cols, rows).at(x, y)
        if hit is not None:
            idx = int(hit.action)
            if 0 <= idx < len(items):
                st.popup = None
                self._popup_select(str(p.get("kind") or ""), items[idx])
                self.dirty = True
                return
        st.popup = None
        # [2026-10-26 审计] 点弹窗外 = 取消：与 Esc 同义，挂起回调一并清掉。
        self._choice_apply = None
        self.dirty = True

    def _popup_select(self, kind, it):
        it = it if isinstance(it, dict) else {"_v": str(it)}
        if kind == "effort":
            self._apply_effort(str(it.get("_v") or ""))
        elif kind == "preset":
            self._apply_preset(str(it.get("_v") or ""),
                               str(it.get("label") or ""))
        elif kind == "permission":
            self._apply_permission(str(it.get("_v") or ""))
        elif kind == "choice":
            # [2026-10-24] 设置项选择：应用后刷新背后设置面板的同位置
            _fn = getattr(self, "_choice_apply", None)
            self._choice_apply = None
            if callable(_fn):
                try:
                    _fn(it.get("_value"))
                except Exception as _e:                 # noqa: BLE001
                    # [2026-10-26 防御性修复] 原来静默 pass 导致上游任何异常
                    # （_agents_ask 里 _open_slash 重开面板失败等）都被吞掉 →
                    # 用户看到"毫无反应"。改成 _notice 显式提示错误，让问题
                    # 可见不再隐形。主修复见 _dialog_select 里给 _agents/
                    # _persona 加的提前 return（让面板保持打开，不走 fallback）。
                    self._notice("选择项动作失败：%s: %s"
                                 % (type(_e).__name__, str(_e)[:80]))
            # [2026-10-24 修] 有些「选择项」的动作不是改配置，而是打开一个内部
            # 输入框（设备管理的 探活/委派/添加/删除/启停）。这类动作会把 _editing
            # 挂回设置面板。此时若再 _open_slash(keep_pos=True) 重建，会把刚建好的
            # 输入框冲掉 —— 表现就是「点了探活/委派毫无反应」。检测到 _editing 就返回。
            _dlg = self.st.dialog
            if isinstance(_dlg, dict) and _dlg.get("_editing"):
                self.dirty = True
                return
            self._open_slash(keep_pos=True)

    def _open_effort_popup(self):
        """composer「思考」按钮：向上弹窗选档位（不再只是循环）。"""
        x0, w = self._meta_button_geo("effort")
        order = [("", "默认"), ("low", "低"), ("medium", "中"),
                 ("high", "高"), ("max", "最高")]
        cur = str(getattr(self.st, "effort", "") or "").strip().lower()
        items = [{"label": lab, "_v": v} for v, lab in order]
        sel = next((i for i, it in enumerate(items) if it["_v"] == cur), 0)
        self._open_popup("effort", "思考档位", items, anchor=x0, min_w=w,
                         sel=sel)

    def _apply_effort(self, val):
        val = str(val or "").strip().lower()
        if not self._config_set("model_params.effort", val):
            self._notice("切换思考档位失败")
            return
        self.st.effort = val
        self.st.status_chip = "思考:%s" % (
            {"low": "低", "medium": "中", "high": "高", "max": "最高",
             "": "默认"}.get(val, val))
        self.st.status_chip_until = time.time() + 1.8
        self.dirty = True

    def _apply_preset(self, name, label=""):
        name = str(name or "").strip()
        if not name or self.client is None:
            self._notice("后端未连接，应用不了预设")
            return
        label = label or name
        # [2026-11-05 用户「agent 工作中为什么不能切换预设」] 回合进行中后端正忙着
        # 跑工具/等模型，同步等一次 HTTP 往返，界面看起来就是「点了没反应、像被
        # 禁用了」。所以只在**回合进行中**（streaming）走「本地先落状态 + 后台线程
        # 提交」，参数由 `cfgmod.apply` 写进运行配置、**下一次模型请求**生效；
        # 已经在生成的那一段不回收，免得打断正在输出的内容。
        # 空闲时仍走原来的同步路径：提示文案与确定性都不变（设置页路径依赖它）。
        if not getattr(self.st, "streaming", False):
            try:
                r = self.client.web_presets_apply(name)
                if isinstance(r, dict) and r.get("error"):
                    raise RuntimeError(str(r.get("error")))
            except Exception as e:                       # noqa: BLE001
                self._notice("应用预设失败：%s" % e)
                self.dirty = True
                return
            self.st.preset = name
            # [2026-11-07 用户反馈·「选择预设会反弹回上一个预设」]
            # 根因：`refresh_status()` 每 5 秒跑一次，里面的 `_refresh_status_cfg`
            # 用 `_cfg_get()` 读的是一份**永不失效的内存快照**（tui_settings._cfg）。
            # 应用预设只改了服务端配置与 st.preset，没扔这份快照 —— 于是下个
            # 轮询周期又拿旧快照里的 current_preset 把 st.preset 盖回去，
            # 界面上就是「选了又弹回上一个」。写完必须让快照失效，重取才是新值。
            self._cfg = None
            self.st.status_chip = "预设:%s" % label
            self.st.status_chip_until = time.time() + 1.8
            self._notice("预设已应用：%s" % label)
            self.dirty = True
            return
        # [2026-11-07 潜在缺陷·失败不回滚] 乐观更新前先记住点击前的档位：
        # 后台提交失败时状态行会一直显示一个服务端并没有生效的预设，
        # 要等下一次 5 秒轮询才自愈（轮询期间若配置也读不到就一直错着）。
        _prev = str(getattr(self.st, "preset", "") or "")
        self.st.preset = name
        self.st.status_chip = "预设:%s" % label
        self.st.status_chip_until = time.time() + 2.4
        self._notice("预设已应用：%s（下一轮请求生效）" % label)
        self.dirty = True
        cli = self.client

        def _bg():
            try:
                r = cli.web_presets_apply(name)
                if isinstance(r, dict) and r.get("error"):
                    raise RuntimeError(str(r.get("error")))
            except Exception as e:                       # noqa: BLE001
                # 只在与本次提交的值仍然一致时回退：期间用户又切了别的档位
                # 并成功的话，这里不能拿旧值把新档位盖掉。
                if str(getattr(self.st, "preset", "") or "") == name:
                    self.st.preset = _prev
                self.st.status_chip = "预设失败:%s" % str(e)[:24]
                self.st.status_chip_until = time.time() + 5.0
                try:
                    self._notice("应用预设失败：%s" % e)
                except Exception:                        # noqa: BLE001
                    pass
                self.dirty = True
            else:
                # 同上：后台提交成功后也要让配置快照失效，否则 5 秒轮询把
                # st.preset 盖回旧值（单次属性赋值，跨线程写是安全的）。
                self._cfg = None

        try:
            import threading
            threading.Thread(target=_bg, name="preset-apply",
                             daemon=True).start()
        except Exception:                                # noqa: BLE001
            _bg()

    def _apply_permission(self, lvl):
        lvl = str(lvl or "").strip()
        if not lvl:
            return
        if self._config_set("permission.level", lvl):
            self._notice("权限档位：%s" % lvl)
            try:
                self.refresh_status()
            except Exception:                                # noqa: BLE001
                pass
        self.dirty = True

    def _focusable_now(self):
        """当前可聚焦的按钮列表 [("meta"|"quick", action)...]（渲染同序）。"""
        try:
            cols, _rows = self._size()
            bc = V.body_cols(self.st, cols)
            return V.focusable_buttons(self.st, V.content_width(bc))
        except Exception:                                # noqa: BLE001
            return [("quick", a) for _l, a in V.QUICK_BUTTONS]

    def _blur_buttons(self):
        if getattr(self.st, "button_focus", -1) >= 0:
            self.st.button_focus = -1
            self.st.composer_sel_src = SEL_SRC_KEYS   # [P0-1b] 键盘离开底部按钮条
            self.dirty = True
