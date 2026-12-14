# -*- coding: utf-8 -*-
"""TUI 目标/团队/计划模式前端：启动、轮询、进度面板、事件流、回合回填。

[2026-10-22 · 路线图 0.35「TUI 拆模块」第一步]
从 `tui_loop.py` 迁出（先搬后改：只移动代码 + 补导入，行为零变更）。
这里只做「引擎状态的前端投影」：真正的状态机在服务端
`goal_mode/engine.py`，TUI 负责 POST 启动、轮询 status/job、
把结果画进进度面板与对话区。

依赖约定：这些方法跑在 `tui_loop.App` 上，用到的 `self` 成员
（`st` / `client` / `_notice` / `_toast` / `_open_ask` / `_ring` /
`_reload_history` / `dirty` / `_goal_*`）全部由 App 提供。
本模块**不**反过来 import tui_loop，避免循环依赖。
"""
from __future__ import annotations

import time

from . import tui_app as V


class GoalModeMixin:
    """目标模式（goal / team / plan）的 TUI 前端一簇方法。"""

    def _goal_start(self, text):
        """启动服务端目标引擎；进度由 _poll_goal 轮询 /v1/mode/status。"""
        self._mode_start("goal", text)

    def _mode_start(self, kind, text):
        """启动服务端模式引擎（goal / team / plan 同一条路）。

        [2026-10-20 修·按回车没反应] plan / team 模式下的回车原来走
        `_run_capture_async("/plan ...")`，而 CLI 的 `/plan` 会**在本进程里真的调模型**
        做规划（`agents.orchestrator.run_one`）：界面上只有一句「命令执行中」，
        没有流式、没有进度、Esc 也中断不了，几十秒到几分钟——用户看到的就是"卡死"。
        `/goal` 早就改成走服务端引擎了（见上面 /run_command 的注释），
        这里把 plan / team 拉齐：POST /v1/mode/<kind>，进度由 _poll_goal 轮询。
        """
        labels = {"goal": "目标", "team": "团队", "plan": "计划"}
        if self.client is None:
            self._notice("后端未连接，%s 模式需要服务端引擎" % labels.get(kind, kind))
            return
        try:
            r = self.client.mode_start(kind, text)
        except Exception as e:                               # noqa: BLE001
            self._notice("启动%s模式失败：%s" % (labels.get(kind, kind), e))
            return
        if isinstance(r, dict) and r.get("error"):
            jid = str(r.get("jid") or "")
            if jid:
                self.st.goal_active = {"jid": jid, "state": "running",
                                       "label": labels.get(kind, kind)}
            self._notice(str(r["error"]))
            self.dirty = True
            return
        jid = str((r or {}).get("jid") or "")
        self.st.goal_active = {"jid": jid, "state": "running",
                               "label": labels.get(kind, kind),
                               "started": time.time()}
        # [2026-10-22 用户反馈「连我的初始提示词都不显示」] 模式引擎接手的是
        # text（不走 /v1/chat 回合），界面上必须先回显这句话，否则整屏只有
        # 「已启动」和进度，用户看不出自己下的指令是什么。
        _echo = str(text or "").strip()
        if _echo:
            self.st.msgs.append(V.Msg("user", _echo, ts=time.time()))
        # 任务流游标：换 jid 就从 0 开始拉，不然会重复/漏掉开头的事件
        self._goal_jid = jid
        self._goal_off = 0
        # [2026-10-22] 目标运行中的「回合产出回填」游标：记住已落库的消息条数，
        # 每轮结束 history 变长就增量刷新一次，用户能看到第 N 轮干了什么。
        self._goal_text = _echo
        self._goal_hist_ready = False
        self._goal_hist_n = 0
        self._goal_hist_at = 0.0
        try:
            # [2026-11-08 task-7] 目标模式的「回合计数基线」必须读本界面正在看的
            # 会话：不带名会落服务端全局 current（多客户端共用后端时读别人的历史，
            # 基线长度一错，后面的增量回填就整段抽风）。
            _h = self.client.history(self.st.session or None) or {}
            _raw = _h.get("messages") if isinstance(_h, dict) else None
            self._goal_hist_n = len(_raw) if isinstance(_raw, list) else 0
            self._goal_hist_ready = True
        except Exception:                                    # noqa: BLE001
            self._goal_hist_n = 0
        self._toast("%s模式已启动（%s）" % (labels.get(kind, kind), jid or "?"))
        self._notice("%s模式已启动：/goal status 看进度 · /goal stop 停"
                     % labels.get(kind, kind))
        self.dirty = True

    # ── 轻量目标模式（agent.goal_light = true）──────────────────
    # 用户口径：「目标模式就是和正常 build 一样，只不过在每轮任务完成
    # 自动触发下一轮任务」。这里不碰服务端引擎，纯 TUI 侧：普通回合跑完后，
    # 若未达上限且上一轮没写 GOAL_DONE，就自动再发一轮。
    def _goal_light_arm(self, text):
        self._goal_light_on = True
        self._goal_light_goal = str(text or "")
        self._goal_light_round = 1
        self._goal_light_mark = len(getattr(self.st, "msgs", []) or [])
        self._goal_light_noprog = 0
        # [2026-11-09 新增·自主动作硬护栏] 轻量目标模式也有"无人值守连跑 20 轮"
        # 的风险，必须和自续引擎用同一套硬上限（token/挂钟/工具次数/连续失败）。
        self._goal_light_budget = {
            "started_at": time.time(), "tokens": 0, "tool_calls": 0,
            "consec_fails": 0, "steps_executed": 0, "last_len": 0,
        }
        # [2026-11-09 新增·可观测] 轻量模式也在开跑前说清楚：当前模型有没有
        # 单价、美元预算闸是否真的生效（模型不在单价表内时金额恒 $0，
        # daily_usd 拦不住它）。只提示，不改默认值。
        try:
            from ..cost import autonomy_budget_notice
            _bi = autonomy_budget_notice()
            if _bi.get("text"):
                self._notice(_bi["text"])
        except Exception as _e_bn:                            # noqa: BLE001
            from ..quiet import note as _q_bn
            _q_bn(_e_bn, "tui_goal:budget_notice")
        from .. import config as _c
        _limit = int(getattr(_c, "GOAL_LIGHT_MAX_ROUNDS", 20) or 20)
        self._notice("目标模式（轻量）：第 1/%d 轮；每轮结束自动续，Esc 停止"
                     % _limit)

    def _goal_light_gate_stop(self, reason, gate, rnd):
        """轻量目标因上限停止：关自动续 + 用户可见原因 + 可检索停止记录。"""
        self._goal_light_on = False
        try:
            from ..i18n import t as _t0
            self._notice(_t0("goal.stop.event", reason=reason))
        except Exception:                                        # noqa: BLE001
            self._notice(str(reason or ""))
        try:
            from ..goal_mode import guard as _g0
            from ..autonomy_stop import record as _sr
            _b = getattr(self, "_goal_light_budget", {}) or {}
            _sr("light", str(gate or ""), str(reason or ""),
                readings={
                    "round": int(rnd or 0),
                    "tokens": int(_b.get("tokens") or 0),
                    "tool_calls": int(_b.get("tool_calls") or 0),
                    "consec_fails": int(_b.get("consec_fails") or 0),
                    "elapsed_s": round(
                        time.time() - float(_b.get("started_at") or time.time()), 1),
                    "limits": dict(_g0.limits()),
                },
                session=str(getattr(self.st, "session", "") or ""))
        except Exception as _e:                                  # noqa: BLE001
            from ..quiet import note as _q
            _q(_e, "tui_goal:light_gate_stop")
        self.dirty = True

    def _goal_light_next(self):
        """混合判定：硬信号优先 + 条件触发独立评判 + 每轮自写提示词。"""
        if not getattr(self, "_goal_light_on", False):
            return
        # [2026-11-08 产品策略] 上一轮命中"真需要人判断"并已暂停：绝不自动
        # 续下一轮，把选择权交回用户（批准后 resume / 调整方案 / stop）。
        _dec = getattr(self, "_goal_light_decision", None)
        if isinstance(_dec, dict) and _dec:
            self._goal_light_on = False
            self._goal_light_decision = None
            from .tui_i18n import t as _t
            self._notice(_t(
                "goal.decision.notice",
                why=str(_dec.get("why") or _dec.get("kind_text") or "")))
            self.dirty = True
            return
        from .. import config as _c
        limit = int(getattr(_c, "GOAL_LIGHT_MAX_ROUNDS", 20) or 20)
        rnd = int(getattr(self, "_goal_light_round", 1) or 1)
        goal = str(getattr(self, "_goal_light_goal", "") or "")

        mark = int(getattr(self, "_goal_light_mark", 0) or 0)
        try:
            window = list(self.st.msgs)[mark:]
        except Exception:                                    # noqa: BLE001
            window = []
        tools = [str(getattr(m, "name", "") or "") for m in window
                 if str(getattr(m, "kind", "")) == "tool"]
        last = ""
        for m in reversed(window):
            if str(getattr(m, "kind", "")) == "assistant":
                last = str(getattr(m, "text", "") or "")
                break

        # [2026-11-09 新增·自主动作硬护栏] 先记账、再判上限，触顶即停：
        # 不再调评判、不再发下一轮（也就不会再有工具/模型调用）。
        _bud = getattr(self, "_goal_light_budget", None)
        if not isinstance(_bud, dict):
            _bud = {"started_at": time.time(), "tokens": 0, "tool_calls": 0,
                    "consec_fails": 0, "steps_executed": 0, "last_len": 0}
            self._goal_light_budget = _bud
        _bud["tool_calls"] = int(_bud.get("tool_calls") or 0) + len(tools)
        if len(window) != int(_bud.get("last_len") or 0):
            _bud["last_len"] = len(window)
            try:
                from .turn_render import _RPL
                _u = getattr(_RPL(), "_LAST_USAGE", {}) or {}
                _p = int(_u.get("prompt") or 0)
                _c2 = int(_u.get("completion") or 0)
                _bud["tokens"] = int(_bud.get("tokens") or 0) + int(
                    _u.get("total") or (_p + _c2))
            except Exception:                                    # noqa: BLE001
                pass
        _bud["consec_fails"] = (0 if tools
                                else int(_bud.get("consec_fails") or 0) + 1)
        try:
            from ..goal_mode import guard as _g
            _gate_name, _gate_why = _g.tripped(_bud)
        except Exception:                                        # noqa: BLE001
            _gate_name, _gate_why = "", ""
        if _gate_why:
            self._goal_light_gate_stop(_gate_why, _gate_name, rnd)
            return

        # ① 硬信号：本轮真的调了 goal_done（正文说完成不算）
        if "goal_done" in tools:
            self._goal_light_on = False
            self._notice("目标模式：已达成（goal_done 硬信号），停在第 %d 轮" % rnd)
            return

        nudge = int(getattr(self, "_goal_light_noprog", 0) or 0)
        nudge = nudge + 1 if not tools else 0
        self._goal_light_noprog = nudge

        if rnd >= limit:
            self._goal_light_gate_stop(
                "目标模式：跑满 %d 轮上限，停下" % limit, "max_rounds", rnd)
            return

        # ② 何时值得花一次独立评判
        said_done = ("GOAL_DONE" in last) or ("完成了" in last[-300:])
        need_judge = (nudge >= 2) or (rnd % 5 == 0) or said_done
        verdict = None
        if need_judge:
            verdict = self._goal_light_judge(goal, tools, last)

        # ③ 评判说达成 -> 收工
        if verdict and verdict.get("met"):
            self._goal_light_on = False
            self._notice("目标模式：评判认为已达成 —— %s"
                         % str(verdict.get("reason") or "")[:60])
            return

        # ④ 自写下一轮提示词
        nxt = ""
        if verdict:
            nxt = str(verdict.get("next_prompt") or "").strip()
        if not nxt:
            nxt = self._goal_light_compose(goal, rnd + 1, limit, tools, last)

        self._goal_light_round = rnd + 1
        self._goal_light_mark = len(getattr(self.st, "msgs", []) or [])
        self._start_turn(nxt)

    def _goal_light_judge(self, goal, tools, last):
        """独立 session 评判（不污染主对话）。失败返回 None。"""
        import json as _json
        prompt = (
            "【目标评判 · 只输出一个 JSON】\n"
            "目标：%s\n"
            "本轮用过的工具：%s\n"
            "本轮最终回复（截断）：%s\n\n"
            "判断目标是否**真正达成**：要求可验证地做到，光在正文里说「完成」不算。\n"
            '输出：{"met": true, "reason": "一句话理由", '
            '"next_prompt": "未达成时给出下一轮该执行的完整提示词；达成则留空"}\n'
            "只输出 JSON，不要任何解释。") % (
                goal[:800], ", ".join(tools[:12]) or "（没有调用工具）",
                (last or "")[:1200])
        try:
            r = self.client.chat(prompt, session="__goal_judge__")
            tid = str((r or {}).get("turn_id") or "")
            if not tid:
                return None
            buf = []
            for kind, data in self.client.stream(tid, timeout=90):
                if kind == "chunk" and isinstance(data, dict):
                    buf.append(str(data.get("text") or ""))
                elif kind == "end":
                    break
            txt = "".join(buf).strip()
            i, j = txt.find("{"), txt.rfind("}")
            if 0 <= i < j:
                return _json.loads(txt[i:j + 1])
        except Exception as e:                               # noqa: BLE001
            from ..quiet import note as _q
            _q(e, "tui_goal:goal_light_judge")
        return None

    def _goal_light_compose(self, goal, nxt_round, limit, tools, last):
        """按本轮实际工具产出拼下一轮提示词（不额外花模型调用）。"""
        did = "、".join(tools[:8]) if tools else "（本轮没有调用任何工具）"
        tail = (last or "").strip()
        tail = tail[-400:] if tail else "（无正文）"
        return (
            "【目标模式 · 自动续跑 第 %d/%d 轮】\n"
            "目标：%s\n"
            "上一轮用过的工具：%s\n"
            "上一轮结尾：%s\n\n"
            "对照目标找出**还缺什么**，直接做缺口，不要重复已完成的。\n"
            "全部达成时调用 goal_done 工具（只在正文写「完成」不算达成）。") % (
                nxt_round, limit, goal[:800], did, tail)
    def _goal_interrupt(self):
        """Esc：请求服务端引擎合作式停止（目标/团队/计划同一入口）。"""
        # [2026-10-27] 轻量模式只清本地标志，没有服务端任务可停
        if getattr(self, "_goal_light_on", False):
            self._goal_light_on = False
            self._notice("目标模式（轻量）已停止（跑到第 %d 轮）"
                         % int(getattr(self, "_goal_light_round", 1) or 1))
        if (getattr(self.st, "goal_active", None)
                and self.client is not None):
            self._goal_stop()

    def _goal_stop(self):
        if self.client is None:
            # 后端没连上：面板状态已经不可信，直接收起，别占着区域
            self.st.goal_active = None
            self._goal_jid = ""
            self._goal_off = 0
            self._goal_hist_ready = False
            self._goal_text = ""
            self._notice("后端未连接，已收起进度面板")
            self.dirty = True
            return
        g = self.st.goal_active or {}
        try:
            r = self.client.mode_stop(g.get("jid"))
        except Exception as e:                               # noqa: BLE001
            self.st.goal_active = None
            self._goal_jid = ""
            self._goal_off = 0
            self._goal_hist_ready = False
            self._goal_text = ""
            self._notice("停止失败（已收起面板）：%s" % e)
            self.dirty = True
            return
        if isinstance(r, dict) and r.get("error"):
            self._notice(str(r["error"]))
        else:
            # [2026-10-21 用户反馈「目标面板站着不消失/无法取消」] 停止请求
            # 发出后立刻收起进度面板（引擎是合作式停止，后台会自己收尾）。
            self.st.goal_active = None
            self._goal_jid = ""
            self._goal_off = 0
            self._goal_hist_ready = False
            self._goal_text = ""
            self._notice(str((r or {}).get("message") or "已请求停止"))
            self._toast("已停止")
        self.dirty = True

    def _goal_resume(self):
        if self.client is None:
            self._notice("后端未连接")
            return
        try:
            r = self.client.mode_resume()
        except Exception as e:                               # noqa: BLE001
            self._notice("续跑失败：%s" % e)
            return
        if isinstance(r, dict) and r.get("error"):
            self._notice(str(r["error"]))
        else:
            jid = str((r or {}).get("jid") or "")
            self.st.goal_active = {"jid": jid, "state": "running",
                                   "started": time.time()}
            # 续跑是一次新的运行：历史游标重算，避免把上一段已展示的消息重复回填
            self._goal_hist_ready = False
            self._goal_hist_n = 0
            self._goal_hist_at = 0.0
            self._notice("目标续跑已启动（%s）" % (jid or "?"))
        self.dirty = True

    def _open_goal_status(self):
        """一屏看服务端目标引擎状态（/goal status）。"""
        d = {}
        if self.client is not None:
            try:
                d = self.client.mode_status(timeout=10) or {}
            except Exception as e:                           # noqa: BLE001
                self._notice("读取目标状态失败：%s" % e)
                return
        goal = d.get("goal") if isinstance(d.get("goal"), dict) else {}
        active = d.get("active") if isinstance(d.get("active"), dict) else {}
        sd = goal.get("selfdrive") if isinstance(goal.get("selfdrive"), dict) else {}
        rows = [
            ("运行中", "%s · %s" % (active.get("kind"), active.get("jid"))
             if active else "没有引擎任务在跑"),
            ("目标", goal.get("goal_id") or "—"),
            ("状态", goal.get("state") or "—"),
            ("已执行", "%s 步 · %s tok" % (goal.get("steps_executed") or 0,
                                       goal.get("tokens") or 0)),
            ("自续", "第 %s/%s 轮 · %s" % (
                sd.get("round") or 0, sd.get("max_rounds") or 0,
                "可续跑" if sd.get("resumable") else "不可续跑")),
            ("原因", str(goal.get("reason") or "")[:200]),
            ("更新", goal.get("updated") or "—"),
        ]
        items = [{"label": k, "note": str(v)} for k, v in rows]
        if active:
            items.append({"label": "停止目标", "note": "停止当前目标引擎",
                          "_goal_act": "stop"})
        else:
            items.append({"label": "继续目标", "note": "恢复最近目标",
                          "_goal_act": "resume"})
        items.append({"label": "刷新状态", "note": "重新读取引擎状态",
                      "_refresh": "goal"})
        self.st.dialog = {"kind": "goal", "title": "目标模式",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "hint": "Enter 停止/继续/刷新 · Esc 关闭"}
        self.dirty = True

    def _poll_goal(self):
        """轮询服务端目标引擎：更新进度面板，结束则回填历史并提示。

        """
        g = self.st.goal_active
        if not g or self.client is None or not self.st.connected:
            return
        # 任务流优先：把引擎的进度事件与「需要你拍板」搬到界面上
        self._poll_goal_job(g)
        try:
            d = self.client.mode_status(timeout=8)
        except Exception:                                    # noqa: BLE001
            return
        if not isinstance(d, dict):
            return
        active = d.get("active") if isinstance(d.get("active"), dict) else None
        goal = d.get("goal") if isinstance(d.get("goal"), dict) else {}
        sd = goal.get("selfdrive") if isinstance(goal.get("selfdrive"), dict) else {}
        if active:
            # 在旧字典上增量更新：started / progress / last_event_at 是面板
            # 「还活着」的证据，整字典替换会把它们冲掉（原来就是这么丢的）。
            _new = dict(g or {})
            _new.update({
                "jid": active.get("jid") or g.get("jid"),
                "state": str(goal.get("state") or "running"),
                # 保留模式标签（目标/计划/团队），否则面板会把团队/计划显示成「目标」
                "label": g.get("label"),
                "steps": goal.get("steps_executed") or 0,
                "tokens": goal.get("tokens") or 0,
                # [2026-10-26 补·TUI 计划逐步进度] 目标引擎逐步进度（done/total）
                "done": goal.get("done") or 0,
                "total": goal.get("total") or 0,
                "round": sd.get("round") or 0,
                "max_rounds": sd.get("max_rounds") or 0,
                # 暂停/失败原因要带到面板上，否则用户看不出为什么停
                "reason": str(goal.get("reason") or ""),
            })
            self.st.goal_active = _new
            self.dirty = True
            # [2026-10-22] 已落库的回合产出增量回填（节流 6s，history 不变则不写盘）
            _t = time.time()
            if _t - float(getattr(self, "_goal_hist_at", 0.0) or 0) >= 6.0:
                self._goal_hist_at = _t
                try:
                    self._goal_history_sync()
                except Exception:                            # noqa: BLE001
                    pass
            return
        state = str(goal.get("state") or "已结束")
        reason = str(goal.get("reason") or "")[:120]
        self.st.goal_active = None
        try:
            self._reload_history()
        except Exception:                                    # noqa: BLE001
            pass
        # 结束后的历史里没有最初那句 /goal 目标：补回，别让用户觉得"我下的指令没了"
        self._goal_echo_restore()
        self._goal_hist_ready = False
        self._goal_text = ""
        _tail = ("（输入 /goal resume 可续跑）"
                 if "PAUSED" in state.upper() else "")
        self._notice("目标模式结束：%s%s%s"
                     % (state, (" · " + reason) if reason else "", _tail))
        self.dirty = True

    def _poll_goal_job(self, g):
        """拉目标/团队/计划引擎的任务流（`GET /v1/mode/job`），把进度搬上界面。

        [2026-10-20 补功能] 之前只轮询 `/v1/mode/status`（一个进度条），引擎**发出的
        每条进度事件都丢了**；最要命的是 `ask_user`：架构/目标模式里引擎问「要不要
        继续/选哪个方案」，TUI 完全看不到，只能干等到超时——用户以为卡住了。
        这里按 offset 增量拉取，ask_user 直接弹底部提问面板；答复仍走
        `/v1/chat/answer`（服务端注释写明这是唯一通道）。
        """
        jid = str((g or {}).get("jid") or "")
        if not jid or self.client is None:
            return
        off = int(getattr(self, "_goal_off", 0) or 0)
        try:
            r = self.client.mode_job(jid, off)
        except Exception:                                    # noqa: BLE001
            return
        if not isinstance(r, dict) or r.get("error"):
            return
        evs = [e for e in (r.get("events") or []) if isinstance(e, dict)]
        # [2026-10-22] 进度事件不再逐条塞进对话（用户反馈「输出一些无关内容」），
        # 收进面板的滚动环（最多留 3 条）当作「正在干什么」的心跳。
        ring = list(((self.st.goal_active or g) or {}).get("progress") or [])
        progressed = False
        for e in evs:
            kind = str(e.get("kind") or "")
            text = str(e.get("text") or "").strip()
            if not text:
                continue
            if kind == "ask_user":
                # 引擎在等用户拍板：贴到底部提问面板（不是中央对话框）
                self._open_ask({"question": text, "allow_input": True,
                                "mode_job": True})
                self._ring()
            elif kind in ("error", "failed"):
                self.st.msgs.append(V.Msg("error", text))
            else:
                ring.append(text[:120])
                progressed = True
        if evs:
            _hold = self.st.goal_active
            if not isinstance(_hold, dict):
                _hold = g if isinstance(g, dict) else {}
                self.st.goal_active = _hold
            _hold["progress"] = ring[-3:]
            if progressed:
                _hold["last_event_at"] = time.time()
            self.dirty = True
        # 游标必须推进：不推进的话下一轮会把同一批事件再拉一遍（ask_user 会反复弹）
        try:
            self._goal_off = int(r.get("offset") or off)
        except (TypeError, ValueError):
            self._goal_off = off

    def _goal_history_sync(self):
        """目标运行中：把服务端**已落库**的回合产出增量搬进对话区。

        [2026-10-22 用户反馈「目标模式什么动静都没有」] 自续回合由服务端发起，
        TUI 拿不到流式内容；以前要等整个目标结束才 reload 一次，中间 96 秒
        屏幕上只有一行"运行中"。现在每轮落库后（history 变长）就刷新一次，
        用户能看到「第 1 轮干了什么」，而不是只能干等。

        基线：进入目标模式时先记下已有消息条数，只有**变长**才刷新，
        避免把目标开始前的历史重复回填。
        """
        if self.client is None:
            return
        try:
            # [2026-11-08 task-7] 同上：增量回填按本界面的会话名读，别读全局 current。
            h = self.client.history(self.st.session or None)
        except Exception:                                    # noqa: BLE001
            return
        if not isinstance(h, dict):
            return
        raw = h.get("messages")
        if not isinstance(raw, list):
            return
        n = len(raw)
        if not getattr(self, "_goal_hist_ready", False):
            self._goal_hist_n = n
            self._goal_hist_ready = True
            return
        if n <= int(getattr(self, "_goal_hist_n", 0) or 0):
            return
        self._goal_hist_n = n
        self._reload_history(h)
        self._goal_echo_restore()

    def _goal_echo_restore(self):
        """把 /goal 的目标原文补回对话区（reload 之后服务端历史里没有它）。"""
        t = str(getattr(self, "_goal_text", "") or "").strip()
        if not t:
            return
        for m in (self.st.msgs or []):
            if getattr(m, "kind", "") == "user" and \
                    str(getattr(m, "text", "") or "") == t:
                return
        self.st.msgs.insert(0, V.Msg("user", t))
        self.st._line_cache.clear()
