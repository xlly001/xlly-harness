# -*- coding: utf-8 -*-
"""设置项独立页面（2026-10-26 用户要求：每个具体设置打开后要有自己的页面）。

[用户原话]「三层还是少了，我说的是每一个具体设置打开后的功能体现 … 每一个设置
需要有具体的页面，高自由度设置需要有自定义选项，选自定义然后输入数字等等。」

原实现只有一条通道：`_edit` 在面板底部挂一个输入行，`_cycle`/`_bool` 原地
循环或翻转。用户看不到「这一项是什么、当前值、默认值、能填什么范围」，候选
档位也没有出口自定义。本模块把设置项升级为**独立页面**：

    设置 › 组 › 子组 › 具体设置        ← 面包屑（title）
    ← 返回上一级                       ← 每页首行，Esc 同义

页面种类（kind 都取自 `_setting_stack[-1]["kind"]`）：
  · bool      布尔 → 当前值 + 说明 + 「开 / 关」两项，应用后回上一级
  · options   固定档位（_cycle/_cycle_term/_cycle_theme）→ 全部档位 + 「自定义…」
  · edit      数值/文本（_edit）→ 当前值 / 默认值 / 类型范围 / 输入行
  · edit(secret)  敏感项 → 只显示「已设置 / 未设置」，输入不回显
  · devices   agentlang 设备列表（名册）→ 选设备进「委托任务」对话页
  · delegate  委托任务输入页 → 发送后**同一页**显示 已发送 / 回执 / 失败原因
  · pick / confirm / result / input  动作类项的选设备、确认、结果、表单页

设计约束：
  · 不新增/删配置键（settings_cli_tui_parity_test 守着 CLI/TUI 对称差）；
  · 页面栈 / 来源页 / 输入缓冲都存在 App 的私有属性 `_setting_stack` 等上，
    首次使用时惰性创建，不改 App.__init__；
  · 键盘事件统一由 `_setting_page_key(k)` 消费（tui_loop._dialog_key 顶部一行
    分发）；Enter 从鼠标路径进来时由 `_dialog_select` 的 kind=="setting"
    分支转给 `_setting_page_enter(it)`；
  · 网络动作（探活/委托/名册）复用 tui_settings 的 `_agents_act` 与
    agents_lang.registry/transport，测试用替身打桩，不联网。
"""
from __future__ import annotations

import os
import re

#: [2026-11-08 C-02/C-03] 取值范围单一来源（tui_state 是纯数据叶子，不成环）。
from .tui_state import (LEADER_TIMEOUT_MAX, LEADER_TIMEOUT_MIN,
                        SCROLL_SPEED_MAX, SCROLL_SPEED_MIN)

#: 设置页的 dialog kind（不是 FILTER_KINDS：输入行由页面自己画成一条 item，
#: 不走面板顶部的筛选/输入缓冲，避免与 slash 面板的过滤语义纠缠）。
SETTING_KIND = "setting"

#: options 页里「自定义…」条目的哨兵值。
CUSTOM = "__custom__"

#: 没有登记默认值的哨兵（区别于「默认值就是 None」）。
MISSING = object()

#: input 页 apply 返回它 = 校验失败，留在输入页（把 page["error"] 显示出来），
#: 不要跳结果页。用于「添加自定义模型」这类多段输入的逐段报错。
STAY = object()

#: 设置组名。放在本模块（tui_settings 已依赖本模块），
#: 供 tui_settings 与页面共用，避免 `tui_settings <-> tui_setting_pages` 循环。
AGENTLANG_GROUP = "agentlang 跨设备互联"
MODEL_GROUP = "模型与出口（模型名·Base URL·API Key·协议）"


#: 数值型设置的取值范围 / 单位：自定义输入校验 + 页面「类型/范围」说明。
#: 只登记真正有语义边界的键；未登记的键只做类型校验（不猜业务范围）。
RANGES = {
    "model_params.temperature": {"type": "float", "min": 0.0, "max": 2.0,
                                 "unit": ""},
    "model_params.top_p": {"type": "float", "min": 0.0, "max": 1.0, "unit": ""},
    "model_params.max_tokens": {"type": "int", "min": 1, "max": 200000,
                                "unit": "tokens"},
    "model_params.max_context_chars": {"type": "int", "min": 1000,
                                       "max": 2000000, "unit": "字符"},
    "model_params.context_window": {"type": "int", "min": 1000,
                                    "max": 2000000, "unit": "tokens"},
    "model_params.tool_timeout": {"type": "int", "min": 1, "max": 3600,
                                  "unit": "秒"},
    "model_params.llm_timeout": {"type": "int", "min": 1, "max": 3600,
                                 "unit": "秒"},
    "model_params.retry_times": {"type": "int", "min": 0, "max": 20,
                                 "unit": "次"},
    "model_params.retry_after_cap": {"type": "int", "min": 0, "max": 600,
                                     "unit": "秒"},
    "model_params.plan_threshold": {"type": "int", "min": 0, "max": 100000,
                                    "unit": ""},
    "agent.max_steps": {"type": "int", "min": 1, "max": 1000, "unit": "步"},
    "agent.keep_recent": {"type": "int", "min": 1, "max": 1000, "unit": "条"},
    "agent.goal_max_steps": {"type": "int", "min": 0, "max": 10000,
                             "unit": "步（0=不限）"},
    "agent.goal_max_tokens": {"type": "int", "min": 0, "max": 100000000,
                              "unit": "tokens"},
    "agent.goal_max_seconds": {"type": "int", "min": 0, "max": 86400,
                               "unit": "秒"},
    "agent.goal_max_consec_fails": {"type": "int", "min": 0, "max": 100,
                                    "unit": "次"},
    "agent.goal_remote_steps": {"type": "int", "min": 0, "max": 1000,
                                "unit": "步"},
    "permission.confirm_timeout": {"type": "int", "min": 1, "max": 3600,
                                   "unit": "秒"},
    "ui.sidebar_auto_min_cols": {"type": "int", "min": 40, "max": 500,
                                 "unit": "列"},
    "ui.wrap_width": {"type": "int", "min": 0, "max": 500,
                      "unit": "列（0=自动）"},
    "ui.scroll_speed": {"type": "int", "min": SCROLL_SPEED_MIN,
                        "max": SCROLL_SPEED_MAX, "unit": "行/格"},
    "ui.leader_timeout": {"type": "float", "min": LEADER_TIMEOUT_MIN,
                          "max": LEADER_TIMEOUT_MAX, "unit": "秒"},
}

#: 敏感键的末段（与 _config_set 的脱敏判定同一套口径）。
_SECRET_TAILS = ("api_key", "apikey", "key", "password", "token", "secret")


def _is_secret_path(path):
    return str(path).split(".")[-1].lower() in _SECRET_TAILS


def _values_type(values):
    """从候选档位推断自定义输入的类型（int/float/str）。"""
    vs = [v for v in (values or []) if v not in (None, "")]
    if not vs:
        return "str"
    if all(isinstance(v, bool) for v in vs):
        return "bool"
    if all(isinstance(v, int) and not isinstance(v, bool) for v in vs):
        return "int"
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vs):
        return "float"
    return "str"


def custom_spec(path, values, unit="", name="自定义", typ=None):
    """构造「自定义…」输入页的类型/范围规格。

    有候选档位的设置一律带自定义入口，类型优先取候选值类型；`RANGES` 里
    登记过的键（温度/最大输出/超时…）额外带上范围与单位，供校验和说明用。
    """
    rng = dict(RANGES.get(str(path)) or {})
    return {
        "type": str(typ or rng.get("type") or _values_type(values)),
        "min": rng.get("min"),
        "max": rng.get("max"),
        "unit": str(unit or rng.get("unit") or ""),
        "name": str(name or "自定义"),
    }


def _fmt_num(v):
    """数值显示：整数值不显示 .0（温度 0.0 -> 0）。"""
    try:
        f = float(v)
        if f == int(f):
            return str(int(f))
        return ("%.4f" % f).rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return str(v)


class SettingPagesMixin:
    """设置项独立页面：页面栈 / 面包屑 / 各类页面 / agentlang 委托对话页。"""

    # ══════════════════════════════════════════════════════════════
    # 页面栈与来源
    # ══════════════════════════════════════════════════════════════

    def _page_stack(self):
        s = getattr(self, "_setting_stack", None)
        if not isinstance(s, list):
            s = []
            self._setting_stack = s
        return s

    def _page_root(self):
        r = getattr(self, "_setting_root", None)
        return r if isinstance(r, dict) else {}

    def _page_origin_for(self, it):
        """定位设置项所在组/子组（跨页面返回时用）。

        通过 `_slash_groups`（组名 → 条目）扫描：先按对象身份找（同一份 dict
        被复用），再按 label 找（测试里会传空字典或复制出来的条目）。
        直接调用 `_settings_agents({})` 等没有面板时退回当前组，再兜底空。
        """
        groups = getattr(self, "_slash_groups", None) or {}
        for matcher in ("id", "label"):
            for gname, gitems in groups.items():
                got = self._walk_origin(gitems, str(gname), "", it, matcher)
                if got:
                    return got
        return {"group": str(getattr(self, "_slash_group_now", "") or ""),
                "sub": "",
                "label": str((it or {}).get("label") or "")}

    @staticmethod
    def _walk_origin(items, gname, sub, target, matcher):
        for x in (items or []):
            if not isinstance(x, dict):
                continue
            sg = x.get("_subgroup")
            if sg:
                got = SettingPagesMixin._walk_origin(
                    sg.get("items") or [], gname, str(sg.get("label") or ""),
                    target, matcher)
                if got:
                    return got
                continue
            if matcher == "id" and target is not None and x is target:
                return {"group": gname, "sub": sub,
                        "label": str(x.get("label") or "")}
            if matcher == "label" and target is not None:
                lab = str((target or {}).get("label") or "")
                if lab and str(x.get("label") or "") == lab:
                    return {"group": gname, "sub": sub, "label": lab}
        return None

    def _page_open(self, it, root_page, origin=None):
        """打开一个独立设置页（root_page 是栈底，name 进面包屑）。"""
        self._setting_root = origin or self._page_origin_for(it)
        self._setting_stack = [root_page]
        self._page_render()

    def _page_close_to_origin(self):
        """关掉页面，恢复来源设置页（组子页 / 子组页 / 顶层），不关整个设置。"""
        root = dict(self._page_root() or {})
        label = str(root.get("label") or "")
        group = str(root.get("group") or "")
        sub = str(root.get("sub") or "")
        self._setting_stack = []
        self._setting_root = None
        # 先置空 dialog：_open_slash(keep_pos=True) 才回落到 _slash_keep_label
        self.st.dialog = None
        self._slash_keep_label = label
        try:
            self._open_slash(keep_pos=True)
        except Exception:                                # noqa: BLE001
            try:
                self._open_slash()
            except Exception:                            # noqa: BLE001
                return
        if group and str(getattr(self, "_slash_group_now", "") or "") != group:
            try:
                self._open_slash_group({"_group": group})
            except Exception:                            # noqa: BLE001
                pass
        if sub and group:
            gi = (getattr(self, "_slash_groups", None) or {}).get(group) or []
            hit = next((x for x in gi
                        if str((x.get("_subgroup") or {}).get("label") or "")
                        == sub), None)
            if hit:
                try:
                    self._open_slash_subgroup(hit)
                except Exception:                        # noqa: BLE001
                    pass
        dlg = self.st.dialog
        if isinstance(dlg, dict):
            dlg["filter"] = ""
            items = list(dlg.get("items") or [])
            for i, x in enumerate(items):
                if label and str(x.get("label") or "") == label:
                    dlg["sel"] = i
                    break
        self.dirty = True

    # ══════════════════════════════════════════════════════════════
    # 渲染
    # ══════════════════════════════════════════════════════════════

    @staticmethod
    def _is_pickable(it):
        if not isinstance(it, dict) or it.get("_info") or it.get("_header"):
            return False
        # [2026-10-26] 标了 `_pickable: False` 的行只接受鼠标点击，
        # 不参与键盘上下移动与 Enter 默认选中（如「从剪贴板粘贴」）。
        return it.get("_pickable", True) is not False

    def _page_title(self):
        root = self._page_root() or {}
        parts = ["设置"]
        for key in ("group", "sub"):
            v = str(root.get(key) or "")
            if v:
                parts.append(v)
        for p in self._page_stack():
            nm = str(p.get("name") or "")
            if nm:
                parts.append(nm)
        return " › ".join(parts)

    def _page_default_sel(self, page, items):
        kind = str(page.get("kind") or "")
        if kind == "devices":
            for i, x in enumerate(items):
                if x.get("_pact") == "peer":
                    return i
            return 0
        if kind in ("edit", "input", "delegate", "model_field"):
            return len(items) - 1
        if kind == "model_form":
            # 向导首页默认落在第一个可编辑字段，不用先按 ↓
            for i, x in enumerate(items):
                if x.get("_mf_field"):
                    return i
            return 0
        for i, x in enumerate(items):
            if x.get("_pact") in ("bool", "option") and x.get("note") == "当前":
                return i
        return 0

    def _page_clamp_sel(self, items, sel):
        n = len(items)
        if not n:
            return 0
        sel = max(0, min(int(sel or 0), n - 1))
        if self._is_pickable(items[sel]):
            return sel
        for d in range(1, n):
            for i in (sel - d, sel + d):
                if 0 <= i < n and self._is_pickable(items[i]):
                    return i
        return 0

    def _page_render(self):
        stack = self._page_stack()
        if not stack:
            return
        page = stack[-1]
        items, hint = self._page_build(page)
        sel = page.get("sel")
        if sel is None:
            sel = self._page_default_sel(page, items)
        sel = self._page_clamp_sel(items, sel)
        page["sel"] = sel
        self.st.dialog = {
            "kind": SETTING_KIND,
            "title": self._page_title(),
            "items": items,
            "all": list(items),
            "sel": sel,
            "filter": "",
            "hint": hint,
            "_page_kind": str(page.get("kind") or ""),
            "_from_slash": True,
        }
        self.dirty = True

    def _page_build(self, page):
        kind = str(page.get("kind") or "")
        fn = getattr(self, "_build_%s" % kind, None)
        if fn is None:
            return ([self._page_back_item()], "Esc 返回上一级")
        return fn(page)

    @staticmethod
    def _page_back_item():
        return {"label": "← 返回上一级", "_pact": "back", "note": "Esc",
                "kw": "back 返回 上一级 esc"}

    @staticmethod
    def _info(label):
        return {"label": str(label), "_info": True}

    # ══════════════════════════════════════════════════════════════
    # 键盘 / Enter
    # ══════════════════════════════════════════════════════════════

    def _page_selected(self):
        dlg = self.st.dialog or {}
        items = list(dlg.get("items") or [])
        if not items:
            return {}
        return items[int(dlg.get("sel") or 0) % len(items)]

    def _setting_page_enter(self, it):
        """Enter/点击提交入口（tui_loop._dialog_select 的 kind=="setting" 分支）。"""
        self._page_enter(it)

    def _setting_page_key(self, k):
        """页面按键：返回 True = 已消费（tui_loop._dialog_key 顶部一行分发）。"""
        stack = self._page_stack()
        if not stack:
            return False
        page = stack[-1]
        kind = str(page.get("kind") or "")
        typing = kind in ("edit", "input", "delegate", "model_field")
        ch = ""
        if isinstance(k, tuple) and k and k[0] == "char":
            ch = str(k[1] or "")
        elif isinstance(k, str) and len(k) == 1 and k.isprintable():
            ch = k
        if typing:
            # [2026-10-26 用户反馈「填 key 连粘贴都不行」] 根因：终端把粘贴投递成
            # ("paste", 文本) 事件（bracketed paste / 无能力时的整段投递），而这里
            # 只认单字符 ("char", ch)，paste 事件落到末尾的「输入页吞掉其它按键」
            # 分支里被直接丢弃 —— 粘贴一个 key 全程没反应。粘贴按整段插入缓冲，
            # 换行去掉（单行输入页），过一遍 _clean_typed 防鼠标残段/控制字符。
            if isinstance(k, tuple) and k and k[0] == "paste":
                page["buffer"] = str(page.get("buffer") or "") + self._clean_input(
                    str(k[1] or ""))
                page["error"] = ""
                self._page_render()
                return True
            if k == "esc":
                self._page_back()
                return True
            if k == "enter":
                self._page_enter(self._page_selected())
                return True
            if k in ("ctrl+v", "cmd+v", "ctrl+shift+v"):
                # 剪贴板直接读取：终端没开 bracketed paste（Windows 控制台常见）
                # 或快捷键走的是 Ctrl+V 而不是终端粘贴通道时，也要能粘。
                self._page_paste_clipboard()
                return True
            if k == "backspace":
                page["buffer"] = str(page.get("buffer") or "")[:-1]
                page["error"] = ""
                self._page_render()
                return True
            if ch:
                page["buffer"] = str(page.get("buffer") or "") + ch
                page["error"] = ""
                self._page_render()
                return True
            if k in ("up", "down", "ctrl+p", "ctrl+n", "pgup", "pgdn",
                     "home", "end"):
                delta = -1 if k in ("up", "ctrl+p", "pgup", "home") else 1
                self._page_move(delta)
                return True
            # 输入页吞掉其它按键：别让字符穿透到对话/筛选
            return True
        if k == "esc":
            self._page_back()
            return True
        if k == "enter":
            self._page_enter(self._page_selected())
            return True
        if k in ("up", "ctrl+p"):
            self._page_move(-1)
            return True
        if k in ("down", "ctrl+n"):
            self._page_move(1)
            return True
        if k in ("pgup", "pgdn"):
            self._page_move(-4 if k == "pgup" else 4)
            return True
        if k in ("home", "end"):
            self._page_move(-10 ** 6 if k == "home" else 10 ** 6)
            return True
        if ch:
            # 选项页不需要打字，吞掉（避免字符落进对话）
            return True
        return False

    def _editing_paste_text(self, dlg, text):
        """面板内输入框（`_editing`）粘贴：整段并进 filter 缓冲，去换行。

        [2026-10-26 用户反馈「填 key 连粘贴都不行」] 这条通道原来只认单字符，
        终端的 paste 事件被丢弃。单行输入，换行一律去掉；控制字符先洗。
        """
        s = self._clean_input(text).replace("\n", "")
        if s and isinstance(dlg, dict):
            dlg["filter"] = str(dlg.get("filter") or "") + s
            self.dirty = True

    def _editing_paste_clipboard(self, dlg):
        """面板内输入框 Ctrl+V：读剪贴板 → 塞进 filter；读不到如实提示。"""
        text = ""
        try:
            prov = getattr(self, "clipboard_provider", None)
            text = str(prov() if callable(prov) else "")
        except Exception:                                # noqa: BLE001
            text = ""
        if not text:
            self._notice("剪贴板是空的（或读不到）")
            return
        self._editing_paste_text(dlg, text)

    def _editing_key(self, dlg, k):
        """面板内输入框（`_editing`）的按键；返回 True = 已消费。

        [2026-10-26] 粘贴与 Ctrl+V 统一从这里走（原来在 `_dialog_key` 里内联，
        既漏了 paste 事件又把 tui_loop 行数顶穿上限）。
        """
        kk = k[0] if isinstance(k, tuple) else k
        if kk == "paste":
            self._editing_paste_text(dlg, str(k[1] or ""))
            return True
        if k == "ctrl+v":
            self._editing_paste_clipboard(dlg)
            return True
        return False

    def _clean_input(self, text):
        """粘贴/批量文本 → 单行输入内容：去控制字符与转义残段。

        `_clean_typed` 是面板与输入框共用的那道卫生检查（鼠标残段
        `[<65;74;66M`、控制字符）；本模块不直接 import tui_loop（会成环），
        按属性取，拿不到就退化为只去控制字符。
        """
        s = str(text or "")
        fn = getattr(self, "_clean_typed", None)
        if not callable(fn):
            fn = getattr(type(self), "_clean_typed", None)
        if callable(fn):
            try:
                s = fn(s)
            except Exception:                            # noqa: BLE001
                pass
        s = s.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "")
        return "".join(ch for ch in s if ch == "\t" or ch.isprintable())

    def _page_paste_clipboard(self):
        """把剪贴板内容插进当前输入页的缓冲（Ctrl+V 路径）。读不到如实提示。"""
        text = ""
        try:
            prov = getattr(self, "clipboard_provider", None)
            text = str(prov() if callable(prov) else "")
        except Exception:                                # noqa: BLE001
            text = ""
        if not text:
            self._notice("剪贴板是空的（或读不到）；也可以直接用鼠标右键/终端粘贴")
            return
        stack = self._page_stack()
        if not stack:
            return
        page = stack[-1]
        page["buffer"] = str(page.get("buffer") or "") + self._clean_input(text)
        page["error"] = ""
        self._page_render()

    def _page_move(self, delta):
        stack = self._page_stack()
        if not stack:
            return
        page = stack[-1]
        dlg = self.st.dialog or {}
        items = list(dlg.get("items") or [])
        if not items:
            return
        sel = int(dlg.get("sel") or 0)
        n = len(items)
        step = -1 if delta < 0 else 1
        for _ in range(n):
            sel = (sel + step) % n
            if self._is_pickable(items[sel]):
                break
        page["sel"] = sel
        dlg["sel"] = sel
        dlg.pop("scroll", None)
        dlg.pop("scroll_row", None)
        self.dirty = True

    def _page_enter(self, it):
        stack = self._page_stack()
        if not stack:
            return
        page = stack[-1]
        # 记住当前选中行：从子页返回时定位回原条目
        try:
            page["sel"] = int((self.st.dialog or {}).get("sel") or 0)
        except (TypeError, ValueError):
            page["sel"] = 0
        it = it if isinstance(it, dict) else {}
        act = str(it.get("_pact") or "")
        kind = str(page.get("kind") or "")
        if act in ("back", "cancel"):
            self._page_back()
            return
        if act == "noop":
            self._page_render()
            return
        if kind == "bool" and act == "bool":
            self._page_apply_bool(page, bool(it.get("_value")))
            return
        if kind == "options" and act == "option":
            v = it.get("_value")
            if v == CUSTOM:
                self._page_push_custom(page)
            else:
                self._page_apply_option(page, v)
            return
        if kind == "edit" and act == "submit":
            self._page_commit_edit(page)
            return
        if act == "paste":
            self._page_paste_clipboard()
            return
        if kind == "input" and act == "submit":
            self._page_commit_input(page)
            return
        if kind == "model_field" and act == "submit":
            self._model_field_commit(page)
            return
        if kind == "model_form":
            if it.get("_mf_field"):
                self._model_field_open(page, str(it.get("_mf_field")))
                return
            if it.get("_mf_action"):
                self._model_form_action(page, str(it.get("_mf_action")))
                return
        if kind == "model_pick" and it.get("_mf_pick") is not None:
            self._model_pick_apply(page, it.get("_mf_pick"))
            return
        if kind == "delegate" and act == "submit":
            self._page_delegate_send(page)
            return
        if act == "peer":
            self._page_pick_peer(page, it)
            return
        if act == "act":
            self._page_do_act(page, str(it.get("_act") or ""))
            return
        if act == "confirm":
            self._page_do_confirm(page, it)
            return
        self._page_render()

    def _page_back(self):
        stack = self._page_stack()
        if len(stack) > 1:
            stack.pop()
            self._page_render()
        else:
            self._page_close_to_origin()

    # ══════════════════════════════════════════════════════════════
    # 配置值：默认值 / 校验 / 写入
    # ══════════════════════════════════════════════════════════════

    def _page_default(self, path):
        """配置键的登记默认值（config_loader.DEFAULTS）；没有返回 MISSING。"""
        path = str(path or "")
        if not path:
            return MISSING
        try:
            from .. import config_loader
            cur = config_loader.DEFAULTS
            for p in path.split("."):
                cur = cur[p]
            return cur
        except Exception:                                # noqa: BLE001
            return MISSING

    def _page_value_text(self, path, secret=False):
        val = self._cfg_val(path)
        if secret:
            return "已设置（不回显）" if val not in (None, "") else "未设置"
        if val is None or val == "" or isinstance(val, (list, dict, tuple)) \
                and not val:
            return "默认"
        if isinstance(val, dict):
            return "表（%d 项）" % len(val)
        if isinstance(val, (list, tuple)):
            return "[%d 项] %s" % (len(val), ", ".join(str(x) for x in val[:5])
                                   + (" …" if len(val) > 5 else ""))
        return str(val)

    def _page_range_text(self, path, spec=None):
        spec = dict(spec or RANGES.get(str(path)) or {})
        typ = str(spec.get("type") or "")
        unit = str(spec.get("unit") or "")
        lo, hi = spec.get("min"), spec.get("max")
        if lo is not None and hi is not None:
            span = "%s ~ %s" % (_fmt_num(lo), _fmt_num(hi))
        elif hi is not None:
            span = "≤ %s" % _fmt_num(hi)
        elif lo is not None:
            span = "≥ %s" % _fmt_num(lo)
        else:
            span = ""
        if typ == "int":
            base = "整数"
        elif typ == "float":
            base = "数字（可带小数）"
        elif typ == "bool":
            base = "开 / 关"
        else:
            base = "文本"
        if span:
            base += " · 范围 %s" % span
        if unit:
            base += " · 单位 %s" % unit
        return base

    def _page_coerce(self, spec, raw):
        """按规格校验输入。返回 (ok, value, error)。"""
        spec = dict(spec or {})
        typ = str(spec.get("type") or "str")
        unit = str(spec.get("unit") or "")
        lo, hi = spec.get("min"), spec.get("max")
        text = str(raw or "")
        val = text
        if typ == "int":
            if not re.fullmatch(r"[+-]?\d+", text):
                return False, None, "输入无效：需要整数（%r）" % text
            try:
                val = int(text)
            except ValueError:                           # pragma: no cover
                return False, None, "输入无效：需要整数（%r）" % text
        elif typ == "float":
            try:
                val = float(text)
            except ValueError:
                return False, None, "输入无效：需要数字（%r）" % text
        elif typ == "bool":
            lv = text.strip().lower()
            if lv in ("1", "y", "yes", "true", "on", "开", "是"):
                val = True
            elif lv in ("0", "n", "no", "false", "off", "关", "否"):
                val = False
            else:
                return False, None, "输入无效：需要 开 / 关"
        elif typ == "list":
            # [2026-10-28] list 型配置（如 permission.auto.allow_tools）以前没有
            # 对应分支，落到底部原样写字符串 —— 一个 list 配置被写成 "a,b,c"。
            # 现在按逗号/顿号/换行切开，写成真正的字符串数组。
            items = [x.strip() for x in re.split(r"[,，、\n\r]+", text)
                     if x.strip()]
            if not items:
                return False, None, "输入无效：至少填一项（多个用逗号分隔）"
            return True, items, ""
        if (isinstance(val, (int, float)) and not isinstance(val, bool)
                and (lo is not None and val < lo or hi is not None and val > hi)):
            return False, None, ("超出范围：%s ~ %s%s"
                                 % (_fmt_num(lo), _fmt_num(hi),
                                    (" " + unit) if unit else ""))
        return True, val, ""

    def _page_restore_default(self, page):
        """留空 = 恢复默认：写回 config_loader.DEFAULTS 的登记值。"""
        path = str(page.get("path") or "")
        default = self._page_default(path)
        if default is MISSING:
            page["error"] = "该配置没有登记默认值，留空未改动"
            self._page_render()
            return
        if self._config_set(path, default):
            self._notice("已恢复默认：%s = %s" % (path, default))
            self._page_close_to_origin()
        else:
            page["error"] = "写入失败（后端拒绝或未连接）"
            self._page_render()

    # ══════════════════════════════════════════════════════════════
    # bool 页
    # ══════════════════════════════════════════════════════════════

    def _page_open_bool(self, it, apply=None, current=None, desc="",
                        name=None):
        """布尔项页面：当前值 + 说明 + 开/关。

        `apply(want)->bool` 返回 False 表示写入失败（留在页面上）；
        `current()` 是当前值回调（TUI 原生开关读的是 st 属性而不是配置键）。
        """
        cur = False
        try:
            cur = bool(current() if callable(current)
                       else self._cfg_val((it.get("_bool") or {}).get("path")))
        except Exception:                                # noqa: BLE001
            cur = False
        page = {"kind": "bool", "name": str(name or it.get("label") or "开关"),
                "path": str((it.get("_bool") or {}).get("path") or ""),
                "current": cur, "apply": apply,
                "desc": str(desc or it.get("note") or ""),
                "sel": None, "error": ""}
        self._page_open(it, page)

    def _build_bool(self, page):
        cur = bool(page.get("current"))
        items = [self._page_back_item(),
                 self._info("当前值：%s" % ("开" if cur else "关"))]
        if page.get("desc"):
            items.append(self._info("说明：%s" % page["desc"]))
        if page.get("path"):
            items.append(self._info("配置键：%s" % page["path"]))
        if page.get("error"):
            items.append(self._info("⚠ %s" % page["error"]))
        items.append({"label": ("✓ 开" if cur else "开"),
                      "note": "当前" if cur else "",
                      "_pact": "bool", "_value": True,
                      "kw": "开 on true 启用"})
        items.append({"label": ("✓ 关" if not cur else "关"),
                      "note": "当前" if not cur else "",
                      "_pact": "bool", "_value": False,
                      "kw": "关 off false 停用"})
        return items, "Enter 应用并返回上一级 · Esc 返回上一级"

    def _page_open_toggle_term(self, it):
        """终端能力开关（鼠标）→ 独立布尔页。"""
        tt = str(it.get("_toggle_term") or "")
        if not tt:
            return
        self._slash_keep_label = str(it.get("label") or "")
        self._page_open_bool(
            it, apply=lambda v: self._toggle_term_apply(tt, bool(v)),
            current=lambda: bool(getattr(self.st, tt, True)),
            desc=str(it.get("desc") or it.get("note") or ""),
            name=str(it.get("label") or tt))

    def _page_apply_bool(self, page, want):
        fn = page.get("apply")
        try:
            ok = fn(want) if callable(fn) else self._bool_apply(
                str(page.get("path") or ""), want)
        except Exception as e:                           # noqa: BLE001
            self._notice("切换失败：%s" % e)
            ok = False
        if ok is False:
            page["error"] = "写入失败（后端拒绝或未连接）"
            self._page_render()
            return
        self._page_close_to_origin()

    # ══════════════════════════════════════════════════════════════
    # options（固定档位 + 自定义）页
    # ══════════════════════════════════════════════════════════════

    def _page_open_options(self, it, values, labels, current, apply,
                           custom=None, desc="", name=None):
        page = {"kind": "options", "name": str(name or it.get("label") or "选择"),
                "it": it, "values": list(values), "labels": list(labels),
                "current": current, "apply": apply,
                "path": str(((it.get("_cycle") or {}).get("path")) or ""),
                "custom": dict(custom or {}), "desc": str(desc or ""),
                "sel": None, "error": ""}
        self._page_open(it, page)

    def _build_options(self, page):
        cur = page.get("current")
        vals = list(page.get("values") or [])
        labels = list(page.get("labels") or [])
        items = [self._page_back_item()]
        cur_txt = "默认" if cur in (None, "") else str(cur)
        items.append(self._info("当前值：%s" % cur_txt))
        if page.get("desc"):
            items.append(self._info("说明：%s" % page["desc"]))
        if page.get("path"):
            items.append(self._info("配置键：%s" % page["path"]))
        if page.get("error"):
            items.append(self._info("⚠ %s" % page["error"]))
        for i, v in enumerate(vals):
            lab = labels[i] if i < len(labels) else str(v)
            is_cur = (v == cur)
            items.append({"label": ("✓ " if is_cur else "") + str(lab),
                          "note": "当前" if is_cur else "",
                          "_pact": "option", "_value": v,
                          "kw": "%s option 档位" % (lab,)})
        spec = dict(page.get("custom") or {})
        if spec:
            hint = self._page_range_text(page.get("path"), spec)
            items.append({"label": "自定义…",
                          "note": "输入任意值 · %s" % hint,
                          "_pact": "option", "_value": CUSTOM,
                          "kw": "custom 自定义 输入 自由"})
        return items, ("Enter 应用并返回上一级 · 选「自定义…」可输任意值 · "
                       "Esc 返回上一级")

    def _page_apply_option(self, page, value):
        fn = page.get("apply")
        try:
            ok = fn(value) if callable(fn) else None
        except Exception as e:                           # noqa: BLE001
            self._notice("应用失败：%s" % e)
            ok = False
        if ok is False:
            page["error"] = "写入失败（后端拒绝或未连接）"
            self._page_render()
            return
        self._page_close_to_origin()

    def _page_push_custom(self, parent):
        spec = dict(parent.get("custom") or {})
        path = str(parent.get("path") or "")
        spec["type"] = str(spec.get("type") or "str")
        page = {"kind": "edit", "name": str(spec.get("name") or "自定义"),
                "path": path, "custom": spec,
                "type": spec["type"], "apply": parent.get("apply"),
                "secret": False, "buffer": "", "error": "", "sel": None,
                "desc": "在固定档位之外自由输入；留空 = 恢复默认"}
        self._page_stack().append(page)
        self._page_render()

    # ══════════════════════════════════════════════════════════════
    # edit（数值 / 文本 / 敏感）页
    # ══════════════════════════════════════════════════════════════

    # ── 结构化配置：不许当自由文本改 ──────────────────────────────
    # 2026-10-28 事故：用户在设置里对 `models.custom` 敲了一段文本，整张自定义
    # 模型表被替换成一个字符串，界面上"模型全没了"。凡是值本来是表（或表数组）
    # 的配置项，都必须在专用界面里改，不能走「输入一行 → 写单键」这条路。
    _STRUCTURED_HINTS = {
        "models.custom": "「模型 → ＋ 添加自定义模型」向导，或 CLI 的 /models add",
        "mcp.servers": "「MCP 外部工具」面板（/mcp）",
        "providers": "「模型与出口」里的 API Key / 接口协议项（按厂商分别填）",
        "model_keys": "「模型 → ＋ 给模型配 API Key」",
        "permission.auto": "「权限与安全 → 自动审批」下的子项",
    }

    @classmethod
    def _structured_hint(cls, path):
        p = str(path or "")
        for key, hint in cls._STRUCTURED_HINTS.items():
            if p == key or p.startswith(key + "."):
                return hint
        return "对应的专用面板"

    @staticmethod
    def _is_structured_value(val):
        """值是否是「整段结构」：表，或数组（含空数组，见下）."""
        return isinstance(val, (dict, list))

    @classmethod
    def _needs_structured_ui(cls, path, typ, cur, default):
        """该配置项能不能用「输入一行」改？

        不能的情况：控件类型不是 `list`，但当前值/默认值是表或数组。
        [2026-10-28] 为什么连**空数组**也算：`mcp.servers` 默认是 `[]`，
        只看当前值的话空列表会被判成"不是结构"，用户一敲就写成字符串，
        之后 `servers` 变成了 str，MCP 面板整个读不出服务器。
        """
        if str(typ or "") == "list":
            return False
        for v in (cur, default):
            if cls._is_structured_value(v):
                return True
        return False

    def _page_open_edit(self, it):
        ed = it.get("_edit") or {}
        path = str(ed.get("path") or "")
        typ = str(ed.get("type") or "str")
        # [2026-10-28] 值本来是结构（表 / 表数组）的，直接挡掉自由文本编辑：
        # 打开输入页就等于给了用户一条"一个字覆盖整段"的路，事后只剩备份可救。
        cur = self._cfg_val(path)
        dft = self._page_default(path)
        if self._needs_structured_ui(path, typ, cur, dft):
            self._notice("%s 是结构化配置，不能用一行文本改（会覆盖整段）；请用%s"
                         % (path, self._structured_hint(path)))
            return
        page = {"kind": "edit", "name": str(it.get("label") or "输入"),
                "path": path, "type": typ,
                "custom": dict(RANGES.get(path) or {}),
                "secret": (typ == "secret" or _is_secret_path(path)),
                "apply": ed.get("_apply"),
                "desc": str(it.get("desc") or it.get("note") or ""),
                "buffer": "", "error": "", "sel": None}
        self._page_open(it, page, origin=self._page_origin_for(it))

    def _build_edit(self, page):
        path = str(page.get("path") or "")
        secret = bool(page.get("secret"))
        items = [self._page_back_item(),
                 self._info("当前值：%s" % self._page_value_text(path, secret))]
        default = self._page_default(path)
        if default is not MISSING:
            if secret:
                items.append(self._info("默认值：%s" % (
                    "已设置" if default not in (None, "") else "未设置")))
            else:
                items.append(self._info("默认值：%s" % (
                    "默认" if default in (None, "") else str(default))))
        else:
            items.append(self._info("默认值：未登记"))
        items.append(self._info(
            "类型/范围：%s" % self._page_range_text(path, page.get("custom"))))
        if page.get("desc"):
            items.append(self._info("说明：%s" % page["desc"]))
        if page.get("error"):
            items.append(self._info("⚠ %s" % page["error"]))
        buf = str(page.get("buffer") or "")
        if buf:
            # 有内容时：输入行（Enter 提交）在前，粘贴行在后
            items.append(self._input_row(buf, secret))
            items.append(self._paste_row())
        else:
            # 空输入时：粘贴入口先出现，输入行保持在末尾（与既有交互/测试一致）
            items.append(self._paste_row())
            items.append(self._input_row(buf, secret))
        return items, ("输入后 Enter 保存 · 可直接粘贴（Ctrl+V 或点「从剪贴板粘贴」）"
                       " · 留空 Enter = 恢复默认 · Esc 返回上一级")

    def _input_row(self, buf, secret):
        """输入行（页面里唯一显示缓冲的那一行）。"""
        if secret:
            shown = ("（已输入 %d 个字符，不回显）" % len(buf)) if buf \
                else "（留空不改）"
        else:
            shown = (buf + "▏") if buf else "（输入新值，留空=恢复默认）"
        return {"label": "❯ %s" % shown, "note": "Enter 保存",
                "_pact": "submit", "kw": "输入 submit 提交 保存"}

    @staticmethod
    def _paste_row():
        """[2026-10-26 用户反馈「填 key 连粘贴都不行」] 可点的粘贴入口。

        除了直接打/按 Ctrl+V，再给一条可点的粘贴行：部分终端（旧 Windows
        控制台）既不发 paste 事件也可能拦 Ctrl+V，鼠标点这一行永远有出路。

        注意：**不可键盘选中**（`_pickable: False`）。它排在输入行后面，如果
        参与选中，`_page_default_sel` 的「最后一行」会落到它身上，Enter 就变成
        粘贴而不是提交 —— 原有用例「输入后 Enter 保存」全部被打断。键盘用户
        走 Ctrl+V，鼠标用户点这一行，两条路都不占提交位。
        """
        return {"label": "从剪贴板粘贴", "note": "点这里 / Ctrl+V / 右键粘贴",
                "_pact": "paste", "_pickable": False,
                "kw": "paste 粘贴 剪贴板 clipboard"}

    def _page_commit_edit(self, page):
        raw = str(page.get("buffer") or "").strip()
        path = str(page.get("path") or "")
        secret = bool(page.get("secret"))
        if not raw and not path:
            # 操作型输入（无配置键）：留空 = 取消，不硬写
            self._notice("输入为空，已取消")
            self._page_close_to_origin()
            return
        if secret:
            if not raw:
                self._notice("留空不改：%s 保持原值" % path)
                self._page_close_to_origin()
                return
        elif not raw:
            self._page_restore_default(page)
            return
        spec = dict(page.get("custom") or {})
        spec.setdefault("type", str(page.get("type") or "str"))
        # [2026-10-26 用户反馈「填 key 连粘贴都不行」] 敏感项（key/token）是自由
        # 文本，不走数值/布尔的范围校验；只去首尾空白，原样写入。
        ok, val, err = ((True, raw, "") if secret
                        else self._page_coerce(spec, raw))
        if not ok:
            page["error"] = err
            self._notice(err)
            self._page_render()
            return
        fn = page.get("apply")
        if callable(fn):
            try:
                res = fn(val)
            except Exception as e:                       # noqa: BLE001
                self._notice("写入失败：%s" % e)
                res = False
            if res is False:
                page["error"] = "写入失败（后端拒绝或未连接）"
                self._page_render()
                return
            self._page_close_to_origin()
            return
        if self._config_set(path, val):
            self._page_close_to_origin()
        else:
            page["error"] = "写入失败（后端拒绝或未连接）"
            self._page_render()

    # ══════════════════════════════════════════════════════════════
    # input（动作型表单输入）页
    # ══════════════════════════════════════════════════════════════

    def _page_push_input(self, name, hint, apply, desc=""):
        page = {"kind": "input", "name": str(name), "hint": str(hint),
                "apply": apply, "desc": str(desc or hint),
                "buffer": "", "error": "", "sel": None}
        self._page_stack().append(page)
        self._page_render()

    def _build_input(self, page):
        items = [self._page_back_item(),
                 self._info("说明：%s" % page.get("desc"))]
        if page.get("error"):
            items.append(self._info("⚠ %s" % page["error"]))
        buf = str(page.get("buffer") or "")
        if page.get("mask") and buf:
            # [2026-10-28] API Key 页：掩码显示，避免截图/旁窥泄露
            shown = "•" * min(len(buf), 24)
        else:
            shown = buf
        items.append({"label": "❯ %s" % ((shown + "▏") if buf else
                                         "（%s）" % page.get("hint")),
                      "note": "Enter 提交", "_pact": "submit",
                      "kw": "输入 submit 提交"})
        if buf:
            items.append(self._paste_row())
        else:
            items.insert(len(items) - 1, self._paste_row())
        return items, ("输入后 Enter 提交 · 可直接粘贴（Ctrl+V 或点「从剪贴板粘贴」）"
                       " · Esc 返回上一级")

    def _page_commit_input(self, page):
        raw = str(page.get("buffer") or "").strip()
        if not raw:
            page["error"] = "输入为空：先填写内容再提交"
            self._page_render()
            return
        fn = page.get("apply")
        sentinel = []

        def _call():
            got = fn(raw) if callable(fn) else None
            if got is STAY:
                sentinel.append(True)
            return got

        lines = self._page_capture(_call)
        if sentinel:
            # 校验失败：留在本页，错误由 apply 写进 page["error"]
            page["buffer"] = raw
            self._page_render()
            return
        page["buffer"] = ""
        page["error"] = ""
        self._page_push_result(str(page.get("name") or "结果") + "结果", lines,
                               replace_top=True)

    # ══════════════════════════════════════════════════════════════
    # result / pick / confirm 页
    # ══════════════════════════════════════════════════════════════

    def _page_push_result(self, name, lines, replace_top=False):
        page = {"kind": "result", "name": str(name or "结果"),
                "lines": [str(x) for x in (lines or []) if str(x).strip()],
                "sel": 0}
        stack = self._page_stack()
        if replace_top and stack:
            stack[-1] = page
        else:
            stack.append(page)
        self._page_render()

    def _build_result(self, page):
        items = [self._page_back_item()]
        lines = list(page.get("lines") or []) or ["（无输出）"]
        for ln in lines:
            items.append(self._info(ln))
        return items, "Esc 返回上一级"

    def _page_push_pick(self, name, action, desc=""):
        page = {"kind": "pick", "name": str(name), "action": str(action),
                "desc": str(desc or ""), "sel": None}
        self._page_stack().append(page)
        self._page_render()

    def _build_pick(self, page):
        items = [self._page_back_item()]
        if page.get("desc"):
            items.append(self._info("说明：%s" % page["desc"]))
        peers = self._page_peers()
        if not peers:
            items.append(self._info("名册为空：先回到设备管理「添加设备」"))
        for p in peers:
            items.append(self._page_peer_item(p))
        return items, "Enter 选设备 · Esc 返回上一级"

    def _page_push_confirm(self, action, peer, title="确认操作", question=""):
        page = {"kind": "confirm", "name": str(title), "action": str(action),
                "peer": dict(peer or {}),
                "question": str(question or ""), "sel": None}
        self._page_stack().append(page)
        self._page_render()

    def _build_confirm(self, page):
        peer = dict(page.get("peer") or {})
        items = [self._page_back_item(),
                 self._info("设备：%s" % str(peer.get("name") or "?"))]
        if page.get("question"):
            items.append(self._info(page["question"]))
        items.append({"label": "确认%s" % ("删除" if page.get("action") == "rm"
                                          else "执行"),
                      "note": "不可撤销", "_pact": "confirm",
                      "kw": "confirm 确认 执行"})
        items.append({"label": "取消", "note": "回上一级", "_pact": "cancel",
                      "kw": "cancel 取消"})
        return items, "Enter 确认 · Esc 取消并返回上一级"

    def _page_do_confirm(self, page, it):
        action = str(page.get("action") or "")
        peer = dict(page.get("peer") or {})
        label = str(it.get("label") or "")
        if label.startswith("取消"):
            self._page_back()
            return
        name = str(peer.get("name") or "")
        lines = self._page_capture(lambda: self._agents_act(action, name))
        # 确认页/选择页一起去掉：结果页直接叠在设备列表上，Esc 一步回列表
        stack = self._page_stack()
        while len(stack) > 1:
            stack.pop()
        self._page_push_result("结果", lines)

    # ══════════════════════════════════════════════════════════════
    # agentlang：设备列表 / 委托任务对话页
    # ══════════════════════════════════════════════════════════════

    # ══════════════════════════════════════════════════════════════
    # 模型：添加自定义模型（表单页）
    # ══════════════════════════════════════════════════════════════

    def _settings_model_add(self, it=None):
        """「＋ 添加自定义模型」→ 向导页（与 Web 控制台「添加模型」同构）。

        [2026-10-28 用户实测] 旧版是「名字|模型id|接口地址|API Key」一行竖线
        语法，用户得自己背格式；对照 Web 控制台的添加模型（提供商下拉 → 名称
        → 模型 ID → 地址 → Key → 获取可用模型），TUI 也改成逐字段表单：
          · 提供商从 `models_catalog.list_providers()` 选，接口地址自动带出；
          · 模型 ID 可手填，也可「获取可用模型」调 `/models` 拉真实列表再选；
          · 只写会被真正消费的字段：provider/name/model_id/base_url/key
            （内核只支持 OpenAI 兼容协议，所以**不做**「接口协议」选择器，
            避免又出现一个不生效的空壳项）；
          · 保存走 `models_catalog.save_custom/activate` + `model_keys`，
            与 CLI `/models add`、Web 控制台同一份存储。
        """
        origin = self._page_origin_for(it or {})
        if not str(origin.get("group") or ""):
            origin = {"group": MODEL_GROUP, "sub": "",
                      "label": "添加自定义模型"}
        draft = {"provider": "custom", "plabel": "自定义（自填地址）",
                 "name": "", "mid": "", "url": "", "key": ""}
        page = {"kind": "model_form", "name": "添加自定义模型",
                "draft": draft, "error": "", "sel": 0}
        self._page_open(it or {}, page, origin=origin)

    # ── 添加模型向导：表单 / 字段输入 / 选择列表 ──────────────────

    @staticmethod
    def _model_provider_label(key):
        try:
            from .. import models_catalog as mc
            for k, label, _base, _hint in mc.list_providers():
                if k == key:
                    return label
            return str((mc.provider_info(key) or {}).get("label") or key)
        except Exception:                                    # noqa: BLE001
            return str(key)

    def _model_inherit_key(self, pk):
        """该提供商**已存**的 Key：(key, 来源说明)。

        [2026-10-28 用户「让模型添加更方便」] 往同一个厂商里加第二个模型时，
        用户不该再粘一遍 key。这里按 `[providers.<slug>].api_key` → 环境变量
        两条来源找，找到就在向导里写明「沿用」，保存时直接带上，也顺带
        让「获取可用模型」在没手填 key 时能跑通。
        """
        pk = str(pk or "").strip()
        if not pk or pk == "custom":
            return "", ""
        try:
            from .. import model_state as MS
            cfg = self._cfg_get()
            cfg = cfg if isinstance(cfg, dict) else {}
            st = MS.provider_status(cfg, pk)
            _lb = str(st.get("label") or "")
            if not _lb or _lb == pk:
                # providers.<slug>.label 常为空，回落到目录里的中文名，
                # 界面才不是「沿用 deepseek 的 Key」这种半截文案。
                _lb = self._model_provider_label(pk)
            if st.get("has_key"):
                return (str(MS.provider_slot(cfg, pk).get("api_key") or ""),
                        _lb)
            if st.get("env_present"):
                env = str(st.get("env") or "")
                key = str(os.environ.get(env) or "") if env else ""
                if key:
                    return key, "环境变量 %s" % env
        except Exception:                                    # noqa: BLE001
            pass
        return "", ""

    def _build_model_form(self, page):
        from .. import models_catalog as mc
        d = dict(page.get("draft") or {})
        pk = str(d.get("provider") or "custom")
        try:
            info = mc.provider_info(pk) or {}
        except Exception:                                    # noqa: BLE001
            info = {}
        default_url = str(info.get("base_url") or "")
        url = str(d.get("url") or default_url or "（提供方默认）")
        key = str(d.get("key") or "")
        # [2026-10-28 用户「让模型添加更方便」] 同厂商加第二个模型时自动沿用
        # 已存 Key：不用再粘一遍，也不用担心「忘了填 key 结果加了不能用」。
        inh_key, inh_src = self._model_inherit_key(pk)
        if key:
            key_txt = "已填（%d 位）" % len(key)
            key_note = "写入 model_keys，掩码保存"
        elif inh_key:
            key_txt = "沿用「%s」的 Key（可不填）" % inh_src
            key_note = "留空即复用该提供商的 key"
        else:
            key_txt = "（未填，可稍后填）"
            key_note = "写入 model_keys，掩码保存"
        items = [self._page_back_item(),
                 self._info("逐项填写：提供商 → 模型 ID → 接口地址 → API Key；"
                            "已存 Key 的厂商会自带，可先「获取可用模型」再选。"),
                 {"label": "提供商：%s" % str(d.get("plabel") or pk),
                  "note": pk + (" · 自动带出地址" if default_url else ""),
                  "_mf_field": "provider", "kw": "provider 提供商 厂商"},
                 {"label": "显示名称：%s" % (str(d.get("name") or "")
                                            or "（同模型 ID）"),
                  "note": "列表里显示的名字",
                  "_mf_field": "name", "kw": "name 名称 显示名"},
                 {"label": "模型 ID：%s" % (str(d.get("mid") or "")
                                           or "（未填，必填）"),
                  "note": "真正发给接口的 id",
                  "_mf_field": "mid", "kw": "model id 模型id"},
                 {"label": "接口地址：%s" % url,
                  "note": "OpenAI 兼容端点（/v1）",
                  "_mf_field": "url", "kw": "base url 地址 端点"},
                 {"label": "API Key：%s" % key_txt,
                  "note": key_note,
                  "_mf_field": "key", "kw": "key 密钥 api key"},
                 {"label": "获取可用模型",
                  "note": ("用「%s」的 Key 调 /models 挑一个" % inh_src)
                          if (inh_key and not key)
                          else "用上面填的地址+Key 调 /models",
                  "_mf_action": "fetch", "kw": "fetch 获取 模型列表 拉取"},
                 {"label": "测试连通", "note": "不发消息，先确认地址/Key 能用",
                  "_mf_action": "test", "kw": "test 测试 连通 probe 探活"},
                 {"label": "保存并设为当前", "note": "写入配置并切模型",
                  "_mf_action": "save", "kw": "save 保存 添加"},
                 {"label": "取消", "note": "Esc", "_pact": "back"}]
        if page.get("error"):
            items.insert(2, self._info("⚠ %s" % page["error"]))
        if page.get("result"):
            items.insert(2, self._info("✓ %s" % page["result"]))
        return items, "↑↓ 选择 · Enter 编辑/执行 · Esc 返回上一级"

    def _model_field_open(self, page, field):
        d = dict(page.get("draft") or {})
        field = str(field or "")
        if field == "provider":
            self._model_provider_pick(page)
            return
        meta = {
            "name": ("显示名称", "可留空，默认用模型 ID", ""),
            "mid": ("模型 ID", "例：deepseek-chat / gpt-5.1 / qwen-max", ""),
            "url": ("接口地址", "例：https://api.deepseek.com/v1（留空=提供方默认）", ""),
            "key": ("API Key", "粘贴厂商 key（sk-...）；掩码显示", "mask"),
        }.get(field)
        if meta is None:
            return
        title, hint, mask = meta
        sub = {"kind": "model_field", "name": title, "field": field,
               "desc": "%s：%s" % (title, hint), "mask": bool(mask),
               "buffer": str(d.get(field) or ""), "error": "", "sel": None}
        self._page_stack().append(sub)
        self._page_render()

    def _build_model_field(self, page):
        items = [self._page_back_item(),
                 self._info("说明：%s" % page.get("desc"))]
        if page.get("error"):
            items.append(self._info("⚠ %s" % page["error"]))
        buf = str(page.get("buffer") or "")
        shown = ("•" * min(len(buf), 24)) if page.get("mask") and buf else buf
        items.append({"label": "❯ %s" % ((shown + "▏") if buf else "（输入后回车）"),
                      "note": "Enter 确认", "_pact": "submit",
                      "kw": "ok 确认 输入"})
        items.append(self._paste_row())
        return items, "输入后 Enter 确认该字段 · Esc 取消（保留原值）"

    def _model_field_commit(self, page):
        field = str(page.get("field") or "")
        raw = str(page.get("buffer") or "").strip()
        form = self._page_stack()[-2] if len(self._page_stack()) > 1 else None
        if not isinstance(form, dict):
            self._page_back()
            return
        d = dict(form.get("draft") or {})
        if field == "mid" and not raw:
            page["error"] = "模型 ID 不能为空"
            self._page_render()
            return
        if field == "url" and raw and not re.match(r"^https?://", raw):
            page["error"] = "接口地址要以 http:// 或 https:// 开头"
            self._page_render()
            return
        if field == "key" and raw and len(raw) < 8:
            page["error"] = "API Key 太短（至少 8 个字符）"
            self._page_render()
            return
        d[field] = raw
        form["draft"] = d
        form["error"] = ""
        self._page_stack().pop()
        self._page_render()

    def _model_provider_pick(self, page):
        rows = []
        try:
            from .. import models_catalog as mc
            for k, label, base, hint in mc.list_providers():
                note = base or hint or ""
                if k == "custom":
                    note = "自填 OpenAI 兼容地址"
                rows.append({"label": label, "note": note,
                             "value": k, "kw": k})
        except Exception as e:                               # noqa: BLE001
            page["error"] = "读取提供商列表失败：%s" % e
            self._page_render()
            return
        pick = {"kind": "model_pick", "name": "选择提供商",
                "desc": "选中后自动带出默认接口地址", "rows": rows,
                "sel": None, "target": "provider"}
        self._page_stack().append(pick)
        self._page_render()

    def _model_pick_apply(self, page, value):
        target = str(page.get("target") or "")
        form = self._page_stack()[-2] if len(self._page_stack()) > 1 else None
        if isinstance(form, dict) and str(form.get("kind")) == "model_form":
            d = dict(form.get("draft") or {})
            if target == "provider":
                d["provider"] = str(value)
                d["plabel"] = self._model_provider_label(str(value))
                try:
                    from .. import models_catalog as mc
                    d["url"] = str((mc.provider_info(str(value)) or {})
                                   .get("base_url") or "")
                except Exception:                        # noqa: BLE001
                    d["url"] = ""
                form["error"] = ""
            elif target == "model":
                d["mid"] = str(value)
                # [2026-10-28 用户「让模型添加更方便」] 从 /models 拉到的真实名称
                # 顺手回填显示名，省得用户再手敲一遍（原来显示名恒等于 id）。
                try:
                    _row = next((r for r in (page.get("rows") or [])
                                 if str(r.get("value") or "") == str(value)), {})
                except Exception:                        # noqa: BLE001
                    _row = {}
                _nm = str((_row or {}).get("name") or "").strip()
                if _nm and not str(d.get("name") or "").strip():
                    d["name"] = _nm
                form["error"] = ""
                form["result"] = ""
            form["draft"] = d
        self._page_stack().pop()
        self._page_render()

    def _build_model_pick(self, page):
        items = [self._page_back_item()]
        if page.get("desc"):
            items.append(self._info(str(page.get("desc"))))
        for row in list(page.get("rows") or []):
            items.append({"label": str(row.get("label") or ""),
                          "note": str(row.get("note") or ""),
                          "_mf_pick": row.get("value"),
                          "kw": str(row.get("kw") or "")})
        if not (page.get("rows") or []):
            items.append(self._info("（没有可选条目）"))
        return items, "Enter 选择 · Esc 返回上一级"

    def _model_form_action(self, page, action):
        if action == "fetch":
            self._model_fetch(page)
            return
        if action == "save":
            self._model_wizard_save(page)
        if action == "test":
            self._model_wizard_test(page)

    def _model_draft_endpoint(self, page):
        """(provider, url, key)：草稿里的地址/Key，缺失处回落到厂商已存值。"""
        from .. import models_catalog as mc
        d = dict(page.get("draft") or {})
        pk = str(d.get("provider") or "custom")
        url = str(d.get("url") or "")
        key = str(d.get("key") or "")
        if not url:
            try:
                url = str((mc.provider_info(pk) or {}).get("base_url") or "")
            except Exception:                                # noqa: BLE001
                url = ""
        if not key:
            key, _src = self._model_inherit_key(pk)
        return pk, url, key

    def _model_wizard_test(self, page):
        """「测试连通」：只调 /models 验证地址+Key，不写配置、不切模型。"""
        from .. import models_catalog as mc
        pk, url, key = self._model_draft_endpoint(page)
        if not url:
            page["error"] = "先填接口地址，或选一个带默认地址的提供商"
            page["result"] = ""
            self._page_render()
            return
        if not key:
            page["error"] = "这个提供商还没有 Key：先填 API Key 再测"
            page["result"] = ""
            self._page_render()
            return
        ok, got = mc.fetch_models(pk, key, base_url=url, timeout=12)
        if not ok:
            page["error"] = "不通：%s" % got
            page["result"] = ""
        else:
            page["error"] = ""
            page["result"] = "通了：%s 返回 %d 个模型" % (url, len(got))
        self._page_render()

    def _model_fetch(self, page):
        from .. import models_catalog as mc
        pk, url, key = self._model_draft_endpoint(page)
        if not url:
            page["error"] = "先填接口地址，再获取可用模型"
            self._page_render()
            return
        ok, got = mc.fetch_models(pk, key, base_url=url, timeout=12)
        if not ok:
            page["error"] = "获取失败：%s" % got
            self._page_render()
            return
        rows = [{"label": e.id, "note": e.name if e.name != e.id else "",
                 "value": e.id, "name": e.name, "kw": e.id} for e in got][:80]
        pick = {"kind": "model_pick", "name": "可用模型",
                "desc": "来自 %s/models（共 %d 个，显示前 80）"
                        " · Enter 选中即回填 ID/名称" % (url, len(got)),
                "rows": rows, "sel": None, "target": "model"}
        self._page_stack().append(pick)
        self._page_render()

    def _model_wizard_save(self, page):
        from .. import models_catalog as mc
        from .. import model_keys
        d = dict(page.get("draft") or {})
        pk = str(d.get("provider") or "custom")
        mid = str(d.get("mid") or "").strip()
        if not mid:
            page["error"] = "模型 ID 必填：先填模型 ID，或「获取可用模型」选一个"
            self._page_render()
            return
        name = str(d.get("name") or "").strip() or mid
        url = str(d.get("url") or "").strip()
        key = str(d.get("key") or "").strip()
        # [2026-10-28 用户「让模型添加更方便」] 没手填 Key 时沿用提供商已存的
        # Key：同厂商加第二个模型只需选厂商 + 填模型 ID，两下就完事。
        _inh_key, _inh_src = ("", "")
        if not key:
            _inh_key, _inh_src = self._model_inherit_key(pk)
            if _inh_key:
                key = _inh_key
        lines = []
        try:
            _exist = mc.get_model(mid, pk)
            if _exist is None:
                ok, msg = mc.save_custom(name, mid, provider=pk,
                                         base_url=url)
                if not ok:
                    page["error"] = "注册模型失败：%s" % msg
                    self._page_render()
                    return
                lines.append("已注册模型：%s（id=%s）" % (name, mid))
            else:
                # [2026-10-28 修·真缺陷：加了第二个却"只有一个"]
                # 同 id 已存在时原来**静默跳过**注册，只在下面打印 key 结果，
                # 用户会以为"加好了"，其实名册里没有新条目。这里如实说明。
                lines.append("该模型 id 已存在（%s），本次只更新它的 Key/地址；"
                             "要并列两个同名 id 请换一个 id 或改显示名"
                             % getattr(_exist, "alias", mid))
            if key:
                ok, msg = model_keys.activate_with_key(mid, key,
                                                       base_url=url,
                                                       label=name)
                if _inh_key:
                    lines.append("Key 沿用「%s」（同厂商免重填）" % _inh_src)
            else:
                ok, msg = mc.activate(mid, provider=pk,
                                      base_url=url or None)
            lines.append(str(msg))
            if not ok:
                page["error"] = "保存失败：%s" % msg
                self._page_render()
                return
            self._cfg = None
            try:
                self.st.model = name
            except Exception:                            # noqa: BLE001
                pass
            if self.client is not None:
                try:
                    self.client.config_reload()
                except Exception:                        # noqa: BLE001
                    pass
            try:
                self.refresh_status()
            except Exception:                            # noqa: BLE001
                pass
            lines.append("已设为当前模型；直接发消息即可验证。")
        except Exception as e:                               # noqa: BLE001
            page["error"] = "保存失败：%s" % e
            self._page_render()
            return
        self._page_push_result("添加模型", lines, replace_top=True)

    def _settings_agents_page(self, it):
        """agentlang 设备管理：打开「设备列表」页（替代原来的 6 项选择浮层）。"""
        origin = self._page_origin_for(it)
        if not str(origin.get("group") or ""):
            origin = {"group": AGENTLANG_GROUP, "sub": "",
                      "label": str((it or {}).get("label") or "")}
        page = {"kind": "devices", "name": "设备管理", "sel": None,
                "action": "delegate", "error": ""}
        self._page_open(it, page, origin=origin)

    def _page_peers(self):
        try:
            from ..agents_lang import registry as R
            return [dict(p) for p in (R.list_peers() or [])]
        except Exception as e:                           # noqa: BLE001
            self._notice("读取设备名册失败：%s" % e)
            return []

    def _page_peer_addr(self, peer):
        try:
            from ..agents_lang import transport as T
            hs = T._hosts(peer)
            if hs:
                return ", ".join("%s:%s" % (h, pt) for h, pt in hs)
        except Exception:                                # noqa: BLE001
            pass
        if peer.get("host"):
            return "%s:%s" % (peer.get("host"), peer.get("port") or "")
        return "无地址（等它来取）"

    def _page_peer_item(self, peer):
        peer = dict(peer or {})
        mark = "●" if peer.get("enabled", True) else "○"
        note = self._page_peer_addr(peer)
        if peer.get("note"):
            note += " · %s" % str(peer["note"])
        return {"label": "%s %s" % (mark, str(peer.get("name") or "?")),
                "note": note, "_pact": "peer", "_peer": peer,
                "kw": "%s 设备 peer 委托 delegate" % str(peer.get("name") or "")}

    def _build_devices(self, page):
        items = [self._page_back_item(),
                 self._info("名册：%d 台 · 选设备进入委托任务"
                            % len(self._page_peers()))]
        if page.get("error"):
            items.append(self._info("⚠ %s" % page["error"]))
        items.append({"label": "探活全部设备", "_pact": "act", "_act": "ping_all",
                      "note": "hello 连通性检查", "kw": "ping 探活 hello 全部"})
        items.append({"label": "探活指定设备…", "_pact": "act", "_act": "ping",
                      "note": "选一台", "kw": "ping 探活 设备 指定"})
        items.append({"label": "添加设备…", "_pact": "act", "_act": "add",
                      "note": "名字@IP:端口", "kw": "add 添加 设备 注册"})
        items.append({"label": "删除设备…", "_pact": "act", "_act": "rm",
                      "note": "选一台并确认", "kw": "rm 删除 设备 移除"})
        items.append({"label": "启用/停用…", "_pact": "act", "_act": "toggle",
                      "note": "选一台", "kw": "toggle 启用 停用 设备"})
        peers = self._page_peers()
        if not peers:
            items.append(self._info("名册为空：先「添加设备」"))
        for p in peers:
            items.append(self._page_peer_item(p))
        return items, ("Enter 选设备委托任务 · 也可探活/添加/删除/启停 · "
                       "Esc 返回上一级")

    def _page_do_act(self, page, act):
        if act == "ping_all":
            lines = self._page_capture(lambda: self._agents_act("ping", ""))
            self._page_push_result("探活结果", lines)
            return
        if act == "ping":
            self._page_push_pick("探活（选设备）", "ping",
                                 "对选中的设备发 hello 探活")
            return
        if act == "add":
            self._page_push_input(
                "添加设备", "名字@IP:端口（可只写名字，逗号多个）",
                lambda raw: self._agents_act("add", raw),
                "写进 agents_lang 名册；只写名字 = 等它来取（无固定地址）")
            return
        if act == "rm":
            self._page_push_pick("删除设备（选设备）", "rm",
                                 "从名册删除，需要二次确认")
            return
        if act == "toggle":
            self._page_push_pick("启用/停用（选设备）", "toggle",
                                 "翻转该设备的启用状态")
            return
        self._page_render()

    def _page_pick_peer(self, page, it):
        peer = dict(it.get("_peer") or {})
        if not peer:
            self._page_render()
            return
        action = str(page.get("action") or "")
        name = str(peer.get("name") or "")
        if action == "delegate":
            self._page_push_delegate(peer)
            return
        if action == "rm":
            self._page_push_confirm("rm", peer, title="确认删除",
                                    question="确定从名册删除 %s？" % name)
            return
        if action == "ping":
            lines = self._page_capture(lambda: self._agents_act("ping", name))
            self._page_push_result("探活结果", lines, replace_top=True)
            return
        if action == "toggle":
            lines = self._page_capture(
                lambda: self._agents_act("toggle", name))
            self._page_push_result("启用/停用结果", lines, replace_top=True)
            return
        self._page_render()

    def _page_push_delegate(self, peer):
        page = {"kind": "delegate", "name": "委托任务",
                "peer": dict(peer or {}), "buffer": "", "result": [],
                "error": "", "sel": None}
        self._page_stack().append(page)
        self._page_render()

    def _build_delegate(self, page):
        peer = dict(page.get("peer") or {})
        items = [self._page_back_item(),
                 self._info("设备：%s" % str(peer.get("name") or "?")),
                 self._info("地址：%s" % self._page_peer_addr(peer)),
                 self._info("状态：%s" % ("启用" if peer.get("enabled", True)
                                         else "已停用"))]
        result = list(page.get("result") or [])
        if result:
            items.append(self._info("── 发送结果 ──"))
            for ln in result:
                items.append(self._info(ln))
        if page.get("error"):
            items.append(self._info("⚠ %s" % page["error"]))
        buf = str(page.get("buffer") or "")
        items.append({"label": "❯ %s" % ((buf + "▏") if buf
                                         else "（输入要委托的任务）"),
                      "note": "Enter 发送", "_pact": "submit",
                      "kw": "delegate 委托 任务 发送 task"})
        hint = ("输入任务后 Enter 发送 · Esc 返回上一级"
                if not result else
                "已发送（结果见上）· 可继续输入再发一条 · Esc 返回上一级")
        return items, hint

    def _page_delegate_send(self, page):
        raw = str(page.get("buffer") or "").strip()
        peer = dict(page.get("peer") or {})
        name = str(peer.get("name") or "")
        if not raw:
            page["error"] = "任务内容为空：先输入要让它做的事"
            self._page_render()
            return
        if not name:
            page["error"] = "没有选中设备：Esc 回设备列表重新选"
            self._page_render()
            return
        lines = self._page_capture(
            lambda: self._agents_act("delegate", "%s|%s" % (name, raw)))
        page["result"] = lines or ["已发送"]
        page["buffer"] = ""
        page["error"] = ""
        page["sel"] = None
        self._page_render()

    # ══════════════════════════════════════════════════════════════
    # 小工具
    # ══════════════════════════════════════════════════════════════

    def _page_capture(self, fn):
        """执行动作并收集期间的 notice 文本（结果页展示用）。"""
        before = len(list(getattr(self.st, "msgs", None) or []))
        try:
            fn()
        except Exception as e:                           # noqa: BLE001
            return ["操作失败：%s: %s" % (type(e).__name__, e)]
        msgs = list(getattr(self.st, "msgs", None) or [])[before:]
        lines = [str(getattr(m, "text", "")) for m in msgs
                 if str(getattr(m, "kind", "") or "") == "notice"]
        return lines or ["操作已提交（无额外输出）"]
