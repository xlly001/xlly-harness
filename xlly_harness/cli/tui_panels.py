# -*- coding: utf-8 -*-
"""TUI 信息面板簇：状态 / 上下文 / 花费 / 任务 / 权限 / 任务树的一屏快照。

[2026-10-27 · 0.44.2 第十五刀] 从 `cli/tui_loop.py` 整段迁出，行为逐字不变：
  `_status_lines` / `_open_status_view` / `_open_context` / `_open_cost` /
  `_open_todos` / `_open_permissions` / `_open_tree`。

信息面板自成一类：它们只做「读一份数据（client.status / 侧栏快照 / 配置）→
拼成 items → 挂到 `self.st.dialog`」，没有自己的状态机，也不处理通用按键
（按键在 tui_dialogs）；独立成模块后 tui_loop 只剩主循环与输入分发。

依赖说明（为什么顶层只放标准库与 `V`）：
  `tui_loop` 在模块级 `from .tui_panels import PanelsMixin`，本文件顶层再
  `import tui_loop` 会形成导入环。本簇方法实际只用到 `V`（`V.Msg` /
  `V.U.trunc`）以及 `self.*`，不需要 `tui_loop` 的模块级名字；`..activity`
  的导入原本就在 `_open_tree` 方法体内（随方法一起搬，保持原位）。
"""
from __future__ import annotations

from . import tui_app as V


def _batch_note(tools):
    """最近一批工具的分项计数（状态视图用；无批次返回"无批次"）。"""
    b = (tools or {}).get("batch") or {}
    if not b.get("total"):
        return "无批次"
    names = "、".join((b.get("failed_names") or [])[:3])
    return ("共 %d：成功 %d 失败 %d 超时 %d 忙碌 %d%s"
            % (int(b.get("total") or 0), int(b.get("ok") or 0),
               int(b.get("fail") or 0), int(b.get("timeout") or 0),
               int(b.get("busy") or 0),
               ("；" + names) if names else ""))


def _memory_recall_note(runtime):
    """上轮记忆主动召回的摘要（开关 / 条数 / 最高相对相关度）。"""
    mr = (runtime or {}).get("memory_recall") or {}
    if not mr:
        return "未上报"
    if not mr.get("enabled"):
        return "关（memory.auto_inject=false）"
    scores = mr.get("last_scores") or []
    return ("开 · 上次 %d 条%s"
            % (int(mr.get("last_count") or 0),
               ("（最高 %.0f%%）" % (max(scores) * 100)) if scores else ""))


def _mcp_note(runtime):
    """外部 MCP 连接摘要（未启用 / server 与工具数 / 放行清单是否开）。"""
    m = (runtime or {}).get("mcp") or {}
    if not m:
        return "未上报"
    if not m.get("enabled"):
        return "未启用"
    return ("%d server / %d 工具%s"
            % (int(m.get("servers") or 0), int(m.get("tools") or 0),
               " · 放行清单开" if m.get("allowlist") else ""))


def _llm_cache_note(llm):
    """LLM 缓存命中摘要；没有数据时返回空串（不往状态行加噪音）。"""
    if not llm or not (llm.get("cache_hit") or llm.get("cache_miss")):
        return ""
    note = " ｜ 缓存命中 %.1f%%" % float(llm.get("cache_rate_pct") or 0.0)
    if llm.get("cache_recent_pct") is not None:
        note += "（近 20 次 %.1f%%）" % float(llm.get("cache_recent_pct"))
    return note


def _budget_note(runtime):
    """预算快照（未上报 / 未设预算 / 今日百分比 + 预警/超支）。"""
    b = (runtime or {}).get("budget") or {}
    if not b:
        return "未上报"
    if not float(b.get("daily_limit") or 0):
        return "未设预算（今日 $%.4f）" % float(b.get("spent_today") or 0)
    note = "今日 $%.4f/$%.2f（%.1f%%）" % (
        float(b.get("spent_today") or 0), float(b.get("daily_limit") or 0),
        float(b.get("today_pct") or 0))
    if b.get("over"):
        note += " ｜ 超支"
    elif b.get("warn"):
        note += " ｜ 预警"
    return note


class PanelsMixin:
    def _status_lines(self):
        """`/status` 的可读摘要（不再把 dict repr 直接倒进对话）。"""
        # [2026-10-22] 用户命令在主线程跑：只探一次（retries=0），后端刚断时
        # 不会在这里干等 10 秒退避；print 由 TUI 的静默 client 包装兜住。
        d = self.client.status(retries=0)
        if not isinstance(d, dict) or d.get("error"):
            return [V.Msg("notice", "/status 失败：%s" % (d,))]
        ctx = d.get("ctx") or {}
        tok = d.get("tokens") or {}
        lines = ["XLLY %s · %s · %s" % (d.get("version") or "?",
                                        d.get("model") or "?",
                                        d.get("provider") or "?")]
        lines.append("会话 %s · 工作区 %s" % (d.get("session") or "?",
                                             d.get("workspace") or "?"))
        if ctx:
            _used = (int(ctx.get("chars") or 0)
                     + int(ctx.get("system") or 0)
                     + int(ctx.get("tools") or 0))
            _budget = int(ctx.get("budget") or 0)
            _ratio = float(ctx.get("ratio") or 0)
            if _budget:
                lines.append("上下文 %d / %d 字符 · %.0f%%"
                             % (_used, _budget, _ratio))
            else:
                lines.append("上下文 %d 字符 · %.0f%%" % (_used, _ratio))
        if tok:
            lines.append("累计 tokens：prompt %s + completion %s（%s 次调用）" % (
                tok.get("prompt", 0), tok.get("completion", 0),
                tok.get("calls", "?")))
        up = d.get("uptime_s")
        if up is not None:
            lines.append("后端已运行 %s 分钟" % int(float(up) / 60))
        if d.get("stale"):
            lines.append("注意：代码有改动未重启（%s）" % (d.get("code_newest") or "?"))
        lines.append("数据根 %s" % (d.get("data_root") or "?"))
        return [V.Msg("notice", ln) for ln in lines]

    def _open_status_view(self):
        """独立状态视图（leader s / 设置中心）：比 /status 更全的一屏快照。"""
        st = self.st
        d = {}
        if self.client is not None:
            try:
                # 用户快捷键打开视图：同 /status，不做长退避
                d = self.client.status(retries=0) or {}
            except Exception:                                # noqa: BLE001
                d = {}
        if not isinstance(d, dict):
            d = {}
        ctx = d.get("ctx") if isinstance(d.get("ctx"), dict) else {}
        tok = d.get("tokens") if isinstance(d.get("tokens"), dict) else {}
        # [2026-11-03 可靠性可观测] status.runtime.llm（重试/故障转移/最近错误）
        _rt2 = d.get("runtime") if isinstance(d.get("runtime"), dict) else {}
        _lm = _rt2.get("llm") if isinstance(_rt2.get("llm"), dict) else {}
        # [2026-11-03 fleet 可解释] status.runtime.fleet（未开启必须如实显示）
        _ft = _rt2.get("fleet") if isinstance(_rt2.get("fleet"), dict) else {}
        # [2026-11-03 工具指标] status.runtime.tools（调用最多/最慢的工具）
        _tm = _rt2.get("tools") if isinstance(_rt2.get("tools"), dict) else {}
        cfg = self._cfg_get()
        agent = cfg.get("agent") if isinstance(cfg.get("agent"), dict) else {}
        up = d.get("uptime_s")
        rows = [
            ("版本", d.get("version") or st.version),
            ("模型", d.get("model") or st.model),
            ("提供方", d.get("provider") or "?"),
            ("会话", d.get("session") or st.session),
            ("工作区", d.get("workspace") or "?"),
            ("工作目录", st.cwd or "?"),
            ("Git 分支", st.branch or "?"),
            ("上下文", "%s 字符 · %.0f%% · 预算 %s" % (
                ctx.get("chars", 0), float(ctx.get("ratio") or 0),
                ctx.get("budget", "?"))),
            ("tokens", "prompt %s + completion %s（%s 次调用）" % (
                tok.get("prompt", 0), tok.get("completion", 0),
                tok.get("calls", "?"))),
            ("LLM 可靠性", ("重试 %d ｜ 故障转移 %d ｜ 失败 %d%s%s"
                           % (int(_lm.get("retries") or 0),
                              int(_lm.get("failovers") or 0),
                              int(_lm.get("errors") or 0),
                              (" ｜ 最近：" + str(_lm.get("last_error"))[:80])
                              if _lm.get("last_error") else "",
                              _llm_cache_note(_lm)))
             if _lm else "未上报"),
            # [2026-11-03 可靠性时间线] 最近 3 条 ok/retry/failover/error 事件
            ("LLM 最近", (" · ".join(
                "%s %s" % (e.get("ts"), e.get("label"))
                for e in (_lm.get("recent") or [])[-3:]) or "无事件")
             if _lm else "未上报"),
            ("Fleet 就绪", (("已就绪：%d peer（%s）"
                             % (int(_ft.get("peers") or 0),
                                "、".join(_ft.get("peer_names") or []) or "?"))
                            if _ft.get("ready") else
                            ("未开启：" + str((_ft.get("reasons") or ["默认关闭"])[0])[:90]))
             + (
                 ("；上次降级：" + str((_ft.get("last_degrade") or {}).get("reason")
                                     or "")[:70])
                 if (_ft.get("last_degrade") or {}).get("kind")
                 in ("not_configured", "insufficient") else "")
             if _ft else "未上报"),
            # [2026-11-03 工具指标] Top 3（调用次数 / 平均耗时 / 失败数）
            ("工具调用", (" · ".join(
                "%s %d次 %.1fms%s" % (t.get("name"), int(t.get("calls") or 0),
                                      float(t.get("avg_ms") or 0),
                                      ("（失败%d%s）"
                                       % (int(t.get("fail") or 0),
                                          "含超时" if t.get("last_error")
                                          == "timeout" else ""))
                                      if t.get("fail") else "")
                for t in (_tm.get("top") or [])[:3]) or "无调用")
             if _tm else "未上报"),
            # [2026-11-03 在途工具] 超时后仍在后台跑的工具（再调用会被 [忙碌] 拒绝）
            ("工具在途", (" · ".join(
                "%s 已 %.0fs" % (x.get("name"), float(x.get("running_s") or 0))
                for x in (_tm.get("inflight") or [])[:3]) or "无")
             if _tm else "未上报"),
            # [2026-11-03 防死循环] 窗口内重复调用排行（>=2 次才列出）
            ("重复调用", (" · ".join(
                "%s×%d" % (x.get("name"), int(x.get("count") or 0))
                for x in ((_tm.get("repeats") or {}).get("top") or [])[:3])
                or "无")
             if _tm else "未上报"),
            # [2026-11-03 并行批次] 最近一批工具的分项计数（成功/失败/超时/忙碌）
            ("最近批次", _batch_note(_tm)),
            # [2026-11-03 记忆主动召回] 上轮注入了几条（相关度门槛过滤后）
            ("记忆召回", _memory_recall_note(_rt2)),
            # [2026-11-03 MCP] 外部 MCP server/工具连接与放行清单状态
            ("MCP", _mcp_note(_rt2)),
            # [2026-11-03 预算] 今日花费/预算百分比与预警状态
            ("预算", _budget_note(_rt2)),
            ("后端运行", ("%d 分钟" % int(float(up) / 60))
             if up is not None else "?"),
            ("后端连接", "已连接" if st.connected else "未连接"),
            ("数据根", d.get("data_root") or "?"),
            ("Agent 架构", str(agent.get("architecture") or "xlly")),
            ("主题 / 光标", "%s / %s" % (st.theme, st.cursor_style)),
            ("显示", "思考%s · 工具%s · 侧栏%s" % (
                "展开" if st.show_thinking else "折叠",
                "展开" if st.show_tool_detail else "折叠",
                "开" if st.sidebar else "关")),
            ("代码状态", "有改动未重启" if d.get("stale") else "最新"),
        ]
        items = [{"label": str(a), "note": str(b)} for a, b in rows]
        self.st.dialog = {"kind": "status", "title": "状态视图",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Esc 关闭"}
        self.dirty = True

    def _open_context(self):
        """上下文占用与构成（DSH 同款：进度条 + 百分比 + 已用/预算 + 三项明细）。

        [2026-10-31 用户「上下文窗口没显示，要和 dsh 一样」] 数据全部来自
        `/v1/status.ctx`（占用率/预算/系统提示词/工具 schema/模型窗口），
        TUI 不再用本地消息长度另估一套；服务端是旧版没有明细时退回本地估算，
        保证面板不空。
        """
        st = self.st
        d = {}
        if self.client is not None:
            try:
                d = self.client.status(retries=0) or {}
            except Exception:                                # noqa: BLE001
                d = {}
        ctx = d.get("ctx") if isinstance(d.get("ctx"), dict) else {}
        # [2026-11-03 压缩可观测] status.runtime.compaction（本进程压缩统计）
        _rt = d.get("runtime") if isinstance(d.get("runtime"), dict) else {}
        _cp = _rt.get("compaction") if isinstance(_rt.get("compaction"), dict) else {}

        def _int(key, fallback=0):
            try:
                return int(ctx.get(key) or fallback or 0)
            except (TypeError, ValueError):
                return int(fallback or 0)

        chars = _int("chars", getattr(st, "ctx_chars", 0))
        # [2026-10-31 用户「上下文具体占用没同步到进度条」] 「历史合计」以
        # 服务端实测的 `history` 为准（旧服务端没有该字段时退回 chars）。
        history = _int("history", chars)
        system = _int("system", getattr(st, "ctx_system", 0))
        tools = _int("tools", getattr(st, "ctx_tools", 0))
        budget = _int("budget", getattr(st, "ctx_budget", 0))
        window = _int("window", getattr(st, "ctx_window", 0))
        hist_user = _int("hist_user", getattr(st, "ctx_hist_user", 0))
        hist_asst = _int("hist_assistant",
                         getattr(st, "ctx_hist_assistant", 0))
        hist_tool = _int("hist_tool", getattr(st, "ctx_hist_tool", 0))
        hist_reason = _int("hist_reasoning",
                           getattr(st, "ctx_hist_reasoning", 0))
        src = str(ctx.get("budget_source")
                  or getattr(st, "ctx_source", "") or "")
        try:
            ratio = float(ctx.get("ratio")
                          or getattr(st, "ctx_ratio", 0.0) or 0.0)
        except (TypeError, ValueError):
            ratio = 0.0
        used = max(chars, history) + system + tools
        if ratio <= 0 and budget > 0:
            ratio = 100.0 * used / budget
        # [2026-10-31 用户「进度条尽量要细分」] 与 footer 同口径：16 格，
        # 末格用 1/8 块（`▏▎▍▌▋▊▉`）表示小数部分 ⇒ 128 档精度
        _cells = 16
        _eighths = int(round(_cells * 8 * max(0.0, min(100.0, ratio)) / 100.0))
        _full, _rem = divmod(max(0, min(_cells * 8, _eighths)), 8)
        _part = " ▏▎▍▌▋▊▉"
        bar = ("█" * _full + (_part[_rem] if _rem else "")
               + "─" * max(0, _cells - _full - (1 if _rem else 0)))

        def _k(n):
            n = int(n or 0)
            if n >= 1000000:
                return "%.1fM" % (n / 1000000.0)
            if n >= 10000:
                return "%.0fK" % (n / 1000.0)
            if n >= 1000:
                return "%.1fK" % (n / 1000.0)
            return str(n)

        if window:
            src_txt = "按窗口推导" if src == "window" else "来自显式配置"
            window_txt = "%s token · %s" % (_k(window), src_txt)
        else:
            window_txt = "未上报"
        rows = [
            ("占用", "%s  %.0f%%" % (bar, ratio)),
            ("已用 / 预算", "%s / %s" % (_k(used), _k(budget) if budget else "?")),
            ("系统提示词", _k(system) if system else "未测得"),
            ("工具定义", _k(tools) if tools else "未测得"),
            ("── 压缩─", ""),
            ("已压缩 / 钉住 / 补回",
             ("%d 次 · 结论 %d 条 · 事实 %d 条（最近省 %s）"
              % (int(_cp.get("compactions") or 0),
                 int(_cp.get("pins") or 0),
                 int(_cp.get("fact_compensated") or 0),
                 _k(int(_cp.get("last_saved_chars") or 0))))
             if _cp else "未上报（旧服务端）"),
            ("── 对话明细 ──", ""),
            ("  用户消息", _k(hist_user)),
            ("  助手回复", _k(hist_asst)),
            ("  工具输出", _k(hist_tool)),
            ("  思考过程", (_k(hist_reason) + "（不计入预算）")
             if hist_reason else "无"),
            ("  历史合计", _k(history)),
            ("余量", _k(max(0, budget - used)) if budget else "?"),
            ("模型窗口", window_txt),
            ("提示", "自动压缩；也可 /compact"),
        ]
        items = [{"label": a, "note": b} for a, b in rows]
        # [2026-11-05 用户「上下文参数从预设剥离，做成右下角菜单里的入口」]
        # 这两项直接在面板里改，不用绕设置中心；要精确值就在输入框敲
        # `/context 200k`（字符预算用 `/context chars 200k`）。
        items.append({"label": "模型窗口（token）…",
                      "note": (str(window_txt).split(" · ")[0] + " · 点开选档")
                      if window else "未上报 · 点开选档",
                      "_ctx_act": "window"})
        items.append({"label": "上下文预算（字符）…",
                      "note": (_k(budget) + " · 点开选档") if budget
                      else "未设 · 点开选档",
                      "_ctx_act": "budget"})
        items.append({"label": "自定义数值",
                      "note": "敲 /context 200k；预算用 /context chars 200k",
                      "_ctx_act": "custom"})
        self.st.dialog = {"kind": "context", "title": "上下文",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "",
                          "hint": "Esc 关闭 · 点 footer 的进度条也能打开"}
        self.dirty = True

    # ── 上下文参数：档位选择 / 精确值 ──────────────────────────────────
    # [2026-11-05] 窗口与预算跟模型绑定，不该由预设顺手改掉，所以收进这一屏。
    # [2026-11-05 用户「是计算机的 1M」] 窗口档位按 2 的幂给精确值：
    # 1M = 1048576，不是 1000000。原来图省事写成 1000000，跟模型真实窗口
    # 差 48576 token。200k 保留十进制——那是 Claude 等厂商的标称窗口值，
    # 现实里就是 200000，不该改成 204800。
    _CTX_WINDOW_CHOICES = (("32k", 32768), ("64k", 65536), ("128k", 131072),
                           ("200k", 200000), ("256k", 262144),
                           ("512k", 524288), ("1M", 1048576))
    # [2026-11-05 用户「为什么预算还是只有 80w」] 原来顶格 80 万是我随手定的，
    # 连系统当前实际生效值都够不着 —— budget_chars() 按
    # window × CHARS_PER_TOKEN × WINDOW_BUDGET_RATIO = 1048576 × 1.0 × 1.0
    # 得出 1048576 字符，比 80 万高 248576。档位补一项 1M 对齐。
    _CTX_BUDGET_CHOICES = (("2 万", 20000), ("5 万", 50000), ("10 万", 100000),
                           ("20 万", 200000), ("40 万", 400000),
                           ("80 万", 800000), ("1M", 1048576))

    def _ctx_open_pick(self, act):
        """上下文面板里的「模型窗口 / 预算」→ 开一张档位列表。"""
        act = str(act or "")
        if act not in ("window", "budget"):
            # 「自定义数值」：不弹新窗，直接把输入框预填好让用户敲
            self.st.dialog = None
            self.st.composer = "/context "
            self.st.cur = len(self.st.composer)
            self._notice("敲 128k 改窗口；字符预算用 /context chars 200k")
            self.dirty = True
            return
        pairs = (self._CTX_WINDOW_CHOICES if act == "window"
                 else self._CTX_BUDGET_CHOICES)
        items = [{"label": name, "note": str(val), "_ctx_val": val,
                  "_ctx_kind": act} for name, val in pairs]
        self.st.dialog = {
            "kind": "ctx_pick",
            "title": "模型窗口（token）" if act == "window" else "上下文预算（字符）",
            "items": items, "all": list(items), "sel": 0, "filter": "",
            "hint": "Enter 应用 · Esc 返回 · 精确值敲 /context 128k"}
        self.dirty = True

    def _ctx_apply_pick(self, it):
        """档位选中 → 写 model_params，写完刷新面板让新值立刻可见。"""
        try:
            val = int((it or {}).get("_ctx_val") or 0)
        except Exception:                                # noqa: BLE001
            return
        kind = str((it or {}).get("_ctx_kind") or "")
        if val <= 0 or kind not in ("window", "budget"):
            return
        key = ("model_params.context_window" if kind == "window"
               else "model_params.max_context_chars")
        if self._config_set(key, val):
            self._notice("%s → %d（下一轮请求生效）" % (
                "模型窗口" if kind == "window" else "上下文预算", val))
            try:
                self.refresh_status()
            except Exception:                            # noqa: BLE001
                pass
            self._open_context()
        self.dirty = True

    @staticmethod
    def _parse_size(text, binary=False):
        """'128k' / '200000' / '5万' / '1m' → 整数。返回 (n, err)。

        [2026-11-05 用户「是计算机的 1M」] binary=True 时 k/m 走 1024 进制
        （1k=1024、1M=1048576），用于 token 类数值；字符预算仍走十进制，
        因为那边的档位是「20 万 / 80 万」这种人眼量级，不是 2 的幂。
        """
        s = str(text or "").strip().lower().replace(",", "").replace("_", "")
        if not s:
            return 0, "没给数值，例：/context 128k"
        mult = 1
        if s.endswith("k"):
            mult, s = (1024 if binary else 1000), s[:-1]
        elif s.endswith("w"):
            mult, s = 10000, s[:-1]
        elif s.endswith("万"):
            mult, s = 10000, s[:-1]
        elif s.endswith("m"):
            mult, s = (1048576 if binary else 1000000), s[:-1]
        try:
            return int(float(s) * mult), ""
        except Exception:                                # noqa: BLE001
            return 0, "看不懂「%s」：写 128k / 200000 / 5万" % text

    def _ctx_set_arg(self, arg):
        """`/context 128k` 改模型窗口；`/context chars 200k` 改字符预算。"""
        raw = str(arg or "").strip()
        if not raw:
            self._open_context()
            return
        key, rest, low = "model_params.context_window", raw, raw.lower()
        for pre in ("chars", "budget", "字符", "预算"):
            if low.startswith(pre):
                key = "model_params.max_context_chars"
                rest = raw[len(pre):].strip()
                break
        # [2026-11-05] 窗口和预算都走 1024 进制：budget_chars() 的窗口推导
        # 本身就是 window × 1.0 = 1048576，用同一个口径才对得上档位表。
        n, err = self._parse_size(rest, binary=True)
        if err or n <= 0:
            self._notice(err or "数值不对，例：/context 128k")
            return
        if n > 2000000:
            self._notice("上限 200 万（窗口 token / 预算字符都一样）")
            return
        if self._config_set(key, n):
            self._notice("%s → %d（下一轮请求生效）" % (
                "字符预算" if key.endswith("chars") else "模型窗口", n))
            try:
                self.refresh_status()
            except Exception:                            # noqa: BLE001
                pass
        self.dirty = True

    def _open_cost(self):
        """Claude Code /cost：token / cache / 花费一屏。"""
        st = self.st
        t = st.tokens or {}
        rows = [
            ("prompt tokens", str(t.get("prompt", 0))),
            ("completion tokens", str(t.get("completion", 0))),
            ("cache", ("%.0f%%" % float(t["cache_pct"]))
             if t.get("cache_pct") is not None else "?"),
            ("花费", ("$%.4f" % float(t["cost"])) if t.get("cost") else "$—"),
            ("上下文", "%.1fK 字符 · %.0f%%"
             % (getattr(st, "ctx_chars", 0) / 1000.0,
                getattr(st, "ctx_ratio", 0.0))),
            ("会话 / 模型", "%s · %s" % (st.session, st.model)),
        ]
        items = [{"label": a, "note": b} for a, b in rows]
        self.st.dialog = {"kind": "cost", "title": "花费与 tokens",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Esc 关闭"}
        self.dirty = True

    def _open_perf(self):
        """`/perf`：trace 性能摘要（模型 vs 工具占比 + 工具排行 + 最慢单次）。

        [2026-11-03 UI/项目对齐] 数据与 `/trace stats` 同一个来源（trace/stats），
        只是换成 TUI 一屏；不经过服务端，读的是本地 trace 文件。
        """
        try:
            from ..trace import stats as _TS
            s = _TS.collect(1)
        except Exception as e:                               # noqa: BLE001
            self._notice("读取性能摘要失败：%s" % e)
            return
        llm = s.get("llm") or {}
        tools = s.get("tools") or {}
        tool_ms = sum(int(t.get("total_ms") or 0) for t in tools.values())
        tool_calls = sum(int(t.get("calls") or 0) for t in tools.values())
        tot = max(int(s.get("total_ms") or 0), 1)
        rows = [
            ("轮次 / 总耗时",
             "%d 轮 · %dms" % (int(s.get("turns") or 0), int(s.get("total_ms") or 0))),
            ("模型",
             "%d 次 · %dms（%.0f%%）"
             % (int(llm.get("calls") or 0), int(llm.get("total_ms") or 0),
                100.0 * int(llm.get("total_ms") or 0) / tot)),
            ("工具",
             "%d 次 · %dms（%.0f%%）"
             % (tool_calls, tool_ms, 100.0 * tool_ms / tot)),
        ]
        _ranked = sorted(tools.items(),
                         key=lambda x: -(int(x[1].get("total_ms") or 0)))[:5]
        for name, t in _ranked:
            _calls = max(int(t.get("calls") or 0), 1)
            rows.append(("工具 " + str(name),
                         "%d 次 · 总 %dms · 均 %dms · 峰 %dms"
                         % (_calls, int(t.get("total_ms") or 0),
                            int(t.get("total_ms") or 0) // _calls,
                            int(t.get("max_ms") or 0))))
        for _ms, _kind, _name in (s.get("slowest") or [])[:5]:
            rows.append(("最慢 " + str(_name), "%dms（%s）" % (int(_ms), _kind)))
        if not tools and not llm.get("calls"):
            rows.append(("没有数据", "今天还没有轨迹（跑一轮对话后再看）"))
        items = [{"label": a, "note": b} for a, b in rows]
        self.st.dialog = {"kind": "perf", "title": "性能摘要（最近 1 天）",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Esc 关闭"}
        self.dirty = True

    def _open_proactive(self):
        """`/proactive`：主动提醒出件箱（服务端 outbox 最近 N 条）。

        [2026-11-03 主动渠道] 与 CLI `/proactive`、工具 `proactive action=inbox`
        同一份数据；触发引擎过门后写 `proactive_outbox.jsonl`，这里读服务端接口。
        """
        items = []
        err = ""
        try:
            d = (self.client.proactive_outbox(30)
                 if self.client is not None else {})
            if isinstance(d, dict) and d.get("error"):
                err = str(d.get("error"))
            items = (d or {}).get("items") or []
        except Exception as e:                               # noqa: BLE001
            err = "%s: %s" % (type(e).__name__, e)
        rows = []
        # [2026-11-03 主动观测] 面板头部先给「今日/总量 + 闸门 + 外送」摘要，
        # 用数据回答「闸门是不是太吵/太哑」；拉不到统计就只显示列表。
        stats = {}
        try:
            stats = (self.client.proactive_stats()
                     if self.client is not None else {}) or {}
        except Exception:                                    # noqa: BLE001
            stats = {}
        ob = stats.get("outbox") or {}
        gate = stats.get("gate") or {}
        wh = stats.get("webhook") or {}
        if ob:
            rows.append(("今日 %d / 共 %d 条" % (int(ob.get("today") or 0),
                                                int(ob.get("total") or 0)),
                         "闸门%s ｜ 今日 %d/%d ｜ 门槛 %.2f ｜ 静默 %s ｜ 外送 %s"
                         % ("开" if gate.get("events_enabled") else "关",
                            int(gate.get("used_today") or 0),
                            int(gate.get("max_per_day") or 0),
                            float(gate.get("min_score") or 0),
                            gate.get("quiet") or "-",
                            "webhook" if wh.get("configured") else "无")))
            days = ob.get("days") or []
            if days:
                rows.append(("近 7 天", "  ".join(
                    "%s %d" % (str(d.get("day"))[-5:], int(d.get("count") or 0))
                    for d in days)))
        dec = stats.get("decisions") or {}
        if dec:
            rows.append(("判定 %d 次" % int(dec.get("total") or 0),
                         "今日 %d ｜ 放行 %d / 拦下 %d ｜ 放行率 %s ｜ 平均分 %s"
                         % (int(dec.get("today") or 0),
                            int(dec.get("acts") or 0),
                            int(dec.get("skips") or 0),
                            ("%.0f%%" % (float(dec.get("act_rate")) * 100))
                            if dec.get("act_rate") is not None else "-",
                            ("%.2f" % dec.get("avg_score"))
                            if dec.get("avg_score") is not None else "-")))
            rr = dec.get("by_reason") or []
            if rr:
                rows.append(("拦下原因", "；".join(
                    "%s ×%d" % (str(r.get("reason"))[:24], int(r.get("count") or 0))
                    for r in rr[:4])))
            kk = dec.get("by_kind") or []
            if kk:
                rows.append(("按类型", "；".join(
                    "%s 放行%d/拦%d" % (str(k.get("kind"))[:16],
                                        int(k.get("acts") or 0),
                                        int(k.get("skips") or 0))
                    for k in kk[:4])))
        if err:
            rows.append(("读取失败", err[:300]))
        elif not items:
            rows.append(("主动提醒", "出件箱为空（过闸门的提醒会出现在这里）"))
        else:
            for it in reversed(items[-20:]):
                rows.append((str(it.get("title") or "主动提醒"),
                             "%s  %s" % (it.get("ts") or "",
                                         str(it.get("content") or "")[:160])))
        dlg_items = [{"label": a, "note": b} for a, b in rows]
        self.st.dialog = {"kind": "proactive",
                          "title": "主动提醒（最近 %d 条）" % len(items),
                          "items": dlg_items, "all": list(dlg_items), "sel": 0,
                          "filter": "",
                          "hint": "Esc 关闭 ｜ CLI 同款：/proactive clear 清空"}
        self.dirty = True

    def _open_eval(self):
        """`/eval`：最近一次离线评测（`xlly eval all`）总览 + 基线 Δ。

        [2026-11-03 评测驱动] 与 CLI `/eval`、WebUI Health 卡同一份数据：
        `<数据根>/eval/eval-all.json`；没有就去服务端 `/v1/eval/last` 兜底。
        """
        d = {}
        try:
            d = (self.client.eval_last() if self.client is not None else {}) or {}
        except Exception as e:                               # noqa: BLE001
            d = {"ok": False, "hint": "%s: %s" % (type(e).__name__, e)}
        if not isinstance(d, dict) or not d.get("ok"):
            try:
                from ..server import routes_admin as _ra
                d = _ra.eval_last_report()
            except Exception:                                # noqa: BLE001
                d = {"ok": False}
        rows = []
        if not isinstance(d, dict) or not d.get("ok"):
            rows = [("还没有评测结果", "先跑 `xlly eval all`（离线、免费）生成")]
        else:
            rep = d.get("report") or {}
            s = rep.get("summary") or {}
            rows.append(("主动闸门",
                         "通过率 %s%% ｜ 误放行 %s ｜ 误拦截 %s"
                         % (s.get("proactive_pass_rate"),
                            s.get("proactive_misallow"),
                            s.get("proactive_misblock"))))
            rows.append(("记忆检索",
                         "precision %s ｜ recall %s ｜ hit@k %s%%"
                         % (s.get("memory_precision"), s.get("memory_recall"),
                            s.get("memory_hit_rate"))))
            try:
                from ..eval import baseline as _bl
                for kind, label in (("proactive", "主动闸门 Δ"),
                                    ("memory", "记忆检索 Δ")):
                    dd = ((rep.get(kind) or {}).get("baseline") or {})
                    for line in _bl.format_diff(dd)[:6]:
                        rows.append((label, line))
            except Exception:                                # noqa: BLE001
                pass
            rows.append(("报告", str(d.get("path") or "")
                         + ((" ｜ " + str(d.get("mtime"))) if d.get("mtime") else "")))
        dlg_items = [{"label": a, "note": b} for a, b in rows]
        self.st.dialog = {"kind": "eval", "title": "离线评测（最近一次）",
                          "items": dlg_items, "all": list(dlg_items), "sel": 0,
                          "filter": "",
                          "hint": "Esc 关闭 ｜ r 重跑 ｜ 更新基线：xlly eval all --update-baseline"}
        self.dirty = True

    # ── 从界面触发评测（2026-11-03 评测驱动 6）──────────────
    def _eval_payload(self):
        if self.client is None:
            return {"ok": False, "error": "没有后端连接"}
        try:
            return self.client.eval_run() or {}
        except Exception as e:                               # noqa: BLE001
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

    def _run_eval_job(self):
        """面板里按 r：后台跑 eval_run（服务端单飞），完成后刷新面板。"""
        self._hint("正在跑离线评测（约 3 秒）…", 6)
        self.dirty = True
        self._spawn_job("离线评测", self._eval_payload, self._after_eval_run)

    def _after_eval_run(self, res):
        res = res or {}
        if res.get("busy"):
            self._notice("上一次评测还在跑，稍后再试")
        elif not res.get("ok"):
            self._notice("评测失败：%s" % (res.get("error") or "未知"))
        else:
            self._notice("评测完成（%ss）" % res.get("seconds"))
        self._open_eval()

    def _open_todos(self):
        """Claude Code /todos：计划 / 任务 / 队列一屏。"""
        try:
            self.refresh_sidebar()
        except Exception:                                    # noqa: BLE001
            pass
        d = self.st.sidebar_data or {}
        items = []
        plan = d.get("plan") or {}
        goal = str(plan.get("goal") or plan.get("plan") or "").strip()
        if goal:
            items.append({"label": "计划：" + goal[:60], "note": ""})
        for tk in (d.get("tasks") or []):
            if isinstance(tk, dict):
                txt = str(tk.get("text") or tk.get("title") or tk.get("task") or tk)
                done = bool(tk.get("done") or tk.get("completed"))
            else:
                txt, done = str(tk), False
            items.append({"label": ("✓ " if done else "○ ") + txt, "note": ""})
        for q in (d.get("queue") or []):
            txt = (str(q.get("task") or q.get("text") or q)
                   if isinstance(q, dict) else str(q))
            items.append({"label": "… " + txt, "note": "队列"})
        if not items:
            items = [{"label": "（当前没有计划/任务）", "note": ""}]
        items.append({"label": "刷新任务", "note": "重新读取计划/任务/队列",
                      "_refresh": "todos"})
        self.st.dialog = {"kind": "todos", "title": "任务",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Esc 关闭"}
        self.dirty = True

    def _open_permissions(self):
        """Claude Code /permissions：权限档位（写 permission.level）。

        [2026-10-21 用户反馈] 只有 3 个档位，不该用全屏对话框——从权限按钮
        向上弹一个按钮宽度的小窗就够。
        """
        cur = str(self._cfg_val("permission.level") or "manual")
        labels = (("manual", "手动审批"), ("auto", "自动审批"),
                  ("full", "全部权限"))
        items = [{"label": lab, "_perm": key, "_v": key}
                 for key, lab in labels]
        x0, w = self._meta_button_geo("permission")
        sel = next((i for i, it in enumerate(items)
                    if it.get("_perm") == cur), 0)
        self._open_popup("permission", "权限档位", items, anchor=x0, min_w=w,
                         sel=sel)

    def _open_tree(self):
        """任务/子代理树：计划 → 任务 → 队列 → 后台活动 → 编队。"""
        try:
            self.refresh_sidebar()
        except Exception:                                    # noqa: BLE001
            pass
        d = self.st.sidebar_data or {}
        items = []
        plan = d.get("plan") or {}
        goal = str(plan.get("goal") or plan.get("plan") or "").strip()
        if goal:
            items.append({"label": "▸ 计划：" + V.U.trunc(goal, 60), "note": ""})
        tasks = d.get("tasks") or []
        if tasks:
            items.append({"label": "▸ 任务（%d）" % len(tasks), "note": ""})
            for tk in tasks:
                if isinstance(tk, dict):
                    txt = str(tk.get("text") or tk.get("title")
                              or tk.get("task") or tk)
                    done = bool(tk.get("done") or tk.get("completed"))
                else:
                    txt, done = str(tk), False
                items.append({"label": "  " + ("✓ " if done else "○ ") + txt,
                              "note": ""})
        queue = d.get("queue") or []
        if queue:
            items.append({"label": "▸ 队列（%d）" % len(queue), "note": ""})
            for q in queue:
                txt = (str(q.get("task") or q.get("text") or q)
                       if isinstance(q, dict) else str(q))
                items.append({"label": "  … " + txt, "note": ""})
        acts = [e for e in (getattr(self, "_activity_entries", []) or [])
                if str(e.get("kind") or "") in
                ("subagent", "task_start", "task_done", "task_error")][-6:]
        if acts:
            items.append({"label": "▸ 子代理 / 后台（%d）" % len(acts),
                          "note": ""})
            try:
                from ..activity import render_line as _rl
            except Exception:                                # noqa: BLE001
                def _rl(e):
                    return "%s %s" % (e.get("ts", ""), e.get("text", ""))
            for e in acts:
                items.append({"label": "  " + _rl(e), "note": ""})
        peers = []
        if self.client is not None:
            try:
                r = self.client.agents_roster(timeout=6)
                if isinstance(r, dict):
                    peers = r.get("peers") or []
            except Exception:                                # noqa: BLE001
                peers = []
        if peers:
            items.append({"label": "▸ 编队（%d）" % len(peers), "note": ""})
            for p in peers:
                if not isinstance(p, dict):
                    continue
                nm = str(p.get("name") or p.get("id") or "?")
                role = str(p.get("role") or "")
                addr = str(p.get("addr") or p.get("host") or "")
                note = " · ".join(x for x in (role, addr) if x)
                items.append({"label": "  • " + nm, "note": note})
        if not items:
            items = [{"label": "（当前没有计划/任务/子代理）", "note": ""}]
        items.append({"label": "刷新任务树", "note": "重新读取侧栏数据",
                      "_refresh": "tree"})
        self.st.dialog = {"kind": "tree", "title": "任务树",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Enter 刷新 · Esc 关闭 · ↑↓ 滚动"}
        self.dirty = True
