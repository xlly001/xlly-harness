# -*- coding: utf-8 -*-
"""TUI 服务端事件状态机：把 /v1 流式事件与任务事件搬进界面状态。

[2026-10-22 · 路线图 0.35「TUI 拆模块」第四刀]
从 `tui_loop.py` 迁出（先搬后改：行为零变更）。这里只做「事件 -> st」的
状态迁移，不画像素、不读终端；渲染仍在 `tui_app.py`。

依赖约定：方法跑在 `tui_loop.App` 上，`st / client / events / dirty /
_notice / _hint / _open_ask / _answer_ask / _start_turn ...` 由 App 提供；
本模块不反向 import tui_loop。
"""
from __future__ import annotations

import os
import time

from . import tui_app as V
from .tui_state import est_gen_tokens, note_gen_tokens
from .tui.terminal.windows_console import set_vt_input as _win_set_vt_input

WIN = os.name == "nt"

#: [2026-11-07 会话隔离] 客户端给流式事件补的会话归属标记。
#: 服务端字段一个不加：这两个键只在 TUI 入队时补上；旧服务端的事件只是
#: 「没有这两个键」，`_ev_owned` 会按当前会话放行（向后兼容）。
SESSION_KEY = "_xlly_session"
EPOCH_KEY = "_xlly_epoch"
#: [P1-01] 内容事件的**回合**身份。会话/代次只能证明「没切会话」，证明不了
#: 「还是本回合」：中断后立刻起新回合，旧流的内容事件与当前会话/代次完全
#: 一致，却会续写进新气泡。带上 turn_id 后由 `_ev_owned` 按回合归属丢弃。
TURN_KEY = "_xlly_turn"


def tag_stream_event(data, session, epoch, turn=None):
    """给一条流式事件补会话归属（返回新 dict，不改调用方对象）。

    `turn` 非空时同时补回合归属；只在内容事件链路上传（P1-01）。
    """
    out = dict(data) if isinstance(data, dict) else {}
    out[SESSION_KEY] = str(session or "")
    out[EPOCH_KEY] = int(epoch)
    if turn:
        out[TURN_KEY] = str(turn)
    return out


def _short_err(text, limit=180):
    one = " ".join(str(text or "").split())
    if len(one) <= limit:
        return one
    return one[:limit - 1] + "…"


def _friendly_error(text):
    """把模型/网络错误翻成用户能懂的一句话（原始错误截断，避免整屏 JSON）。"""
    t = _short_err(text)
    low = str(text or "").lower()
    if "401" in low or "unauthorized" in low or "invalid api key" in low \
            or ("api key" in low and "invalid" in low):
        return ("[!] 模型 API Key 无效或未配置：按 /connect 填写，"
                "或 Ctrl+P → 模型 → 选模型配 Key。\n原始错误：" + t)
    if "403" in low or "forbidden" in low:
        return "[!] 没有权限（403）：这个 Key 可能没有该模型/接口权限。\n原始错误：" + t
    if "429" in low or "rate limit" in low:
        return "[!] 请求太频繁（429）：稍等再试，或换一个模型。\n原始错误：" + t
    if "404" in low and "model" in low:
        return "[!] 模型不存在或不可用（404）：检查配置里的 model 名称。\n原始错误：" + t
    if any(k in low for k in ("timeout", "timed out", "connection",
                              "max retries", "network", "无法连接")):
        return ("[!] 连不上模型 API（网络或 base_url 不通）：检查网络/代理与 "
                "[openai].base_url。\n原始错误：" + t)
    if "context" in low and ("token" in low or "length" in low):
        return "[!] 上下文超限：用 /compact 压缩或开新会话。\n原始错误：" + t
    return t


class EventMixin:
    """apply_event / _usage：服务端事件 -> 界面状态。"""

    def apply_event(self, ev, data):
        """事件分发入口：心跳/任务完成/中断过滤后，按族交给下面的子方法。"""
        st = self.st
        # [2026-11-07 会话隔离] 先判归属：切会话后旧流迟到的分片/错误一律不落
        # 当前视图；无归属字段的旧格式事件按当前会话放行（见 `_ev_owned`）。
        if not self._ev_owned(data):
            return
        # [2026-10-26 专家团] 每个事件都记一次「最近活动时间」：状态行用它区分
        # 「模型在算」和「卡住了」；空事件也算活动（心跳）。
        try:
            st.last_event_ts = time.time()
            # [2026-10-26] 首次事件时间：回合收尾要报「首字延迟」。
            if not getattr(st, "first_event_ts", 0):
                st.first_event_ts = st.last_event_ts
        except Exception:                                # noqa: BLE001
            pass
        if self._ev_prelude(ev, data):
            return
        if ev in ("content", "thinking", "reasoning", "thinking_done"):
            self._ev_stream(ev, data)
        elif ev in ("tool_call", "tool_result"):
            self._ev_tool(ev, data)
        elif ev in ("usage", "ask_user", "error"):
            self._ev_ask(ev, data)
        elif ev in ("budget", "warning", "compact"):
            self._ev_budget(ev, data)
        elif ev in ("tools_planned", "note", "steer", "step",
                    "arch_start", "arch_step", "arch_note", "hotload",
                    "queue", "proactive"):
            self._ev_hint(ev, data)
        elif ev == "_connected":
            self._ev_connected(data)
        elif ev in ("_refresh_done", "_shell_done"):
            self._ev_local(ev, data)
        elif ev in ("_cmd_output", "_optimized"):
            self._ev_cmd(ev, data)
        elif ev in ("final", "end", "_done"):
            self._ev_final(ev, data)

    def _ev_owned(self, data) -> bool:
        """这条事件是否属于当前会话/当前回合。

        兼容约定：没有归属字段（旧服务端事件、本地事件）时一律按「当前会话」
        放行 —— 宁可多渲染一条，也不能因为缺字段把整轮输出吃掉。

        [P1-01] 有回合标记时再验一层回合身份：`_turn_owner` 记录
        turn_id -> 发起序号，和当前 `_turn_seq` 对不上就是旧回合的迟到内容，
        直接丢弃（中断后新回合 `_turn_asst=None`，否则旧流会续写进新气泡）。
        """
        if not isinstance(data, dict):
            return True
        if EPOCH_KEY in data:
            try:
                if int(data.get(EPOCH_KEY)) != int(
                        getattr(self, "_sess_epoch", 0) or 0):
                    return False
            except (TypeError, ValueError):
                return True
        elif SESSION_KEY in data:
            if (str(data.get(SESSION_KEY) or "")
                    != str(getattr(self.st, "session", "") or "")):
                return False
        tid = str(data.get(TURN_KEY) or "")
        if tid:
            owner = getattr(self, "_turn_owner", None) or {}
            if tid in owner:
                return int(owner[tid]) == int(
                    getattr(self, "_turn_seq", 0) or 0)
            cur = str(getattr(self, "turn_id", "") or "")
            # 未登记的回合（重连补流）只能拿当前 turn_id 兜底；
            # 当前还没有 turn_id 时放行，交由后续终局身份闸处理。
            if cur and tid != cur:
                return False
        return True

    def _ev_turn_id(self, data) -> str:
        """取这条事件的回合身份；事件没带时回落到当前回合（P2-03）。"""
        d = data if isinstance(data, dict) else {}
        tid = str(d.get(TURN_KEY) or d.get("turn_id") or "")
        return tid or str(getattr(self, "turn_id", "") or "")

    def _ev_prelude(self, ev, data) -> bool:
        """入口处理：后台任务完成回调、中断后丢弃半截事件。返回 True=已消费。"""
        if ev == "_job_done":
            token = str(data.get("token") or "")
            job = self._jobs.pop(token, None)
            if not job:
                return True
            name = str(job.get("name") or "后台任务")
            err = str(data.get("err") or "")
            if err:
                self._notice("%s失败：%s" % (name, err))
            else:
                try:
                    job["done"](data.get("res"))
                except Exception as e:                       # noqa: BLE001
                    self._notice("%s处理失败：%s" % (name, e))
            self.dirty = True
            return True
        if self._interrupted and ev not in ("end", "_done", "error"):
            # 中断后服务端可能还有半截 content/reasoning/tool 事件，丢弃
            return True
        return False

    def _note_gen(self, ntok):
        """[2026-11-04] 记一片生成量：token 估算进滑窗（状态行 ≈N tok/s 用）。

        计量失败绝不能让流式事件断掉，所以一律吞异常 —— 这只是显示用的估算。
        """
        try:
            note_gen_tokens(self.st, ntok)
        except Exception:                                    # noqa: BLE001
            pass

    def _ev_stream(self, ev, data) -> None:
        """流式内容：正文 / 思考分段 / 思考增量 / 思考收尾。"""
        st = self.st
        if ev == "content":
            txt = str(data.get("text") or "")
            if not txt:
                return
            # [2026-11-07 会话隔离] 只续写「本回合自己那条」assistant：切换会话
            # 后视图末尾往往是历史回放出来的 assistant，不能再往上粘新分片。
            last = st.msgs[-1] if st.msgs else None
            if last is not None and last is getattr(self, "_turn_asst", None):
                last.text += txt
                self._turn_asst = last
            else:
                st.msgs.append(V.Msg("assistant", txt, ts=time.time()))
                self._turn_asst = st.msgs[-1]
            try:
                st.turn_content_chars = int(
                    getattr(st, "turn_content_chars", 0) or 0) + len(txt)
            except Exception:                            # noqa: BLE001
                pass
            # [2026-11-04 用户「状态行后面加上每秒多少 token」] 生成吞吐计量：
            # 服务端只在每步结束发 usage，生成中只有字符增量 —— 这里按同一批
            # 增量累计 token 估算并打时间戳，状态行据此显示 ≈N tok/s。
            self._note_gen(est_gen_tokens(txt))
            self._turn_reasoning = None   # 正文之后的新思考独立成块
            st.turn_phase = "streaming"    # [2026-10-26] 正文在流，不是"思考中"
        elif ev == "thinking":
            # 思考块开始标记：只表示「下一段 reasoning 另起一块」，不建空块
            # （后端是多段思考，reasoning 分片没有自己的「开始」事件）
            self._turn_reasoning = None
        elif ev == "reasoning":
            txt = str(data.get("text") or "")
            if not txt:
                return
            try:
                st.turn_reasoning_chars = int(
                    getattr(st, "turn_reasoning_chars", 0) or 0) + len(txt)
            except Exception:                            # noqa: BLE001
                pass
            # 推理也是模型生成出来的 token，同样计入当前速率（见 _note_gen）
            self._note_gen(est_gen_tokens(txt))
            # [2026-10-26] 只在还没出正文时算"思考"；正文已经流起来就别回退
            if str(getattr(st, "turn_phase", "") or "") != "streaming":
                st.turn_phase = "thinking"
            m = self._turn_reasoning
            if m is not None and any(x is m for x in st.msgs):
                m.text += txt
            else:
                m = V.Msg("thinking", txt, ts=time.time())
                self._turn_reasoning = m
                st.msgs.append(m)
        elif ev == "thinking_done":
            m = self._turn_reasoning
            if m is not None and any(x is m for x in st.msgs):
                # 思考块只算自己的持续时间，不再拿整轮 stream_t0 冒充
                t0 = float(getattr(m, "ts", 0.0) or st.stream_t0 or time.time())
                m.elapsed = max(0.1, time.time() - t0)

    def _ev_tool(self, ev, data) -> None:
        """工具调用开始 / 结果回填（按 tcid 精确匹配，缺失则取最近一张卡）。"""
        st = self.st
        if ev == "tool_call":
            args = data.get("args") or {}
            if not isinstance(args, dict):
                args = {"raw": args}
            self._turn_reasoning = None
            # 工具执行期间也要有「在干什么」：长命令/写大文件可能静默几十秒
            st.phase = "执行工具 %s" % str(data.get("name") or "?")
            st.turn_phase = "tool"          # [2026-10-26] 状态行头部据此切换
            st.tool_t0 = time.time()
            st.tool_name = str(data.get("name") or "?")
            st.msgs.append(V.Msg("tool", name=str(data.get("name") or "?"),
                                 args=args, ts=time.time(),
                                 pending=True,
                                 tcid=str(data.get("id")
                                          or data.get("tool_call_id") or "")))
        elif ev == "tool_result":
            st.phase = ""      # 工具回来了：阶段清空，等下一步模型输出
            st.turn_phase = "thinking"
            st.tool_t0 = 0.0
            st.tool_name = ""
            # [2026-10-20 0.35] 字段以服务端实际发的为准：{id,name,ok,preview,elapsed}
            # 原来读 output/result + 用 error 反推成败 —— 后端根本不发这两个键，
            # 于是工具卡正文恒空、失败的工具显示成成功。
            out = str(data.get("preview") or data.get("output")
                      or data.get("result") or "")
            # [2026-12-08] full 只供展开态使用，不参与折叠摘要；缺字段时
            # 保持空串，由渲染层回退 preview（兼容旧服务端/历史会话）。
            full = str(data.get("full") or "")
            ok = bool(data["ok"]) if "ok" in data else not data.get("error")
            el = float(data.get("elapsed") or 0.0)
            rid = str(data.get("id") or data.get("tool_call_id") or "")
            target = None
            if rid:
                for m in reversed(st.msgs):
                    if m.kind == "tool" and getattr(m, "tcid", "") == rid:
                        target = m
                        break
            if target is None:
                for m in reversed(st.msgs):
                    if m.kind == "tool":
                        target = m
                        break
            if target is not None:
                # 后端没给 elapsed 时用客户端收到 tool_call 的时间兜底，
                # 保证命令/工具卡上也有真实耗时。
                if el <= 0 and getattr(target, "ts", 0):
                    el = max(0.0, time.time() - float(target.ts))
                target.preview, target.ok, target.elapsed = out, ok, el
                target.full = full
                # [2026-11-15 修·工具刷屏] 结果回了：同一张卡从「等待 N 秒」
                # 直接变结果行，等待中间态不留在历史里。
                target.pending = False
                target.wait_s = 0.0
                target.wait_step = 0
                target.wait_text = ""

    def _ev_live_note(self, data, txt) -> None:
        """等待类提示原地刷新：改写最后一张未回结果的工具卡，不进历史。

        [2026-11-15 修·工具刷屏] 判定口径与渲染层一致：只认 `pending` 的工具卡。
        找不到待回卡片（例如等待发生在别的会话）时退化成 footer 状态行，
        **绝不追加消息** —— 等待提示永远不占历史行。
        """
        st = self.st
        try:
            secs = float(data.get("waited_s") or 0.0)
        except (TypeError, ValueError):
            secs = 0.0
        try:
            step = int(data.get("step") or 0)
        except (TypeError, ValueError):
            step = 0
        for m in reversed(st.msgs):
            if m.kind == "tool" and bool(getattr(m, "pending", False)):
                m.wait_s, m.wait_step, m.wait_text = secs, step, txt
                break
        if txt:
            st.phase = txt[:60]
        self.dirty = True

    def _ev_ask(self, ev, data) -> None:
        """用量记账 / 提问与权限确认 / 错误收尾。"""
        st = self.st
        if ev == "usage":
            self._usage(data)
        elif ev == "ask_user":
            # 提问/权限确认走同一通道（server hook -> ask_user 事件）
            # [2026-10-26 专家团实测] 这里原来只弹选项、不切状态行，于是
            # 「服务端在等你回答」时状态行仍显示「思考中 90s」—— 用户可能在
            # 等一个其实在等自己的回合。
            st.turn_phase = "asking"
            self._open_ask(data)
            self._ring()
        elif ev == "error":
            # [P2-03] 先取回合身份再复位：只有错误确实属于提问面板所在的
            # 回合才清面板；别的回合（mode_job / 旧回合）的提问不能陪葬。
            _etid = self._ev_turn_id(data)
            st.msgs.append(V.Msg("error", _friendly_error(
                data.get("error") or data.get("message") or "错误")))
            self.running = False
            st.streaming = False
            self._interrupted = False
            self._turn_reasoning = None
            self._clear_ask_for(_etid)
            self._ring()

    def _ev_budget(self, ev, data) -> None:
        """预算告警 / 通用告警 / 上下文压缩提示。"""
        st = self.st
        if ev == "budget":
            # [2026-10-26 专家团实测] 服务端 `agent/loop.py` 发的是
            # {"level": "over"|"warn", "spent": float, "limit": float}，
            # 旧代码读 text/message/warning 三个键全不存在，于是兜底成
            # 字面量 `budget` —— 用户只看到一行「! budget」，花了多少全丢。
            # 这里按真实字段渲染，金额/上限必须出现在文案里。
            _lv = str((data or {}).get("level") or "warn")
            _spent = (data or {}).get("spent")
            _limit = (data or {}).get("limit")

            def _money(v):
                try:
                    return "%.2f" % float(v)
                except (TypeError, ValueError):
                    return str(v)

            if _spent is not None and _limit is not None:
                if _lv == "over":
                    _txt = ("预算超了：已花 %s / 上限 %s"
                            "（调高 cost.budget 或用 /cost 查看明细）"
                            % (_money(_spent), _money(_limit)))
                else:
                    _txt = ("预算接近上限：已花 %s / 上限 %s"
                            % (_money(_spent), _money(_limit)))
            else:                       # 字段缺失时退化成可读文案，别显示裸事件名
                _txt = "预算告警（服务端未给出金额）"
            st.msgs.append(V.Msg("warn", _txt))
        elif ev == "warning":
            st.msgs.append(V.Msg("warn", str(data.get("text")
                                            or data.get("message")
                                            or data.get("warning") or ev)))
        elif ev == "compact":
            # 服务端上下文治理：显示压缩前后占用与节省量（Claude Code 的 auto-compact 提示）
            gov = data if isinstance(data, dict) else {}
            before = gov.get("ratio_before")
            after = gov.get("ratio_after")
            saved = gov.get("saved_chars")
            try:
                if after is not None:
                    st.ctx_ratio = float(after)
            except (TypeError, ValueError):
                pass
            bits = []
            if before is not None and after is not None:
                bits.append("%s%% → %s%%" % (before, after))
            if saved:
                bits.append("省 %s 字符" % saved)
            deep = bool(gov.get("deep"))
            # [2026-10-20] 自动压缩是**状态**，不进对话：否则长任务里每步压缩都会
            # 往对话塞一行，把思考/工具/命令全顶走（用户反馈截图）。
            self._hint("上下文已压缩%s%s"
                       % ("（模型摘要）" if deep else "",
                          ("：" + " · ".join(bits)) if bits else ""))
            self.st.status_chip = "已压缩"
            self.st.status_chip_until = time.time() + 6.0
            self._ctx_warned = False

    def _ev_hint(self, ev, data) -> None:
        """计划/提示类：工具预告、note/steer、步号、架构进度、热加载。"""
        st = self.st
        if ev == "tools_planned":
            # [2026-10-20 0.35] 后端发的是 {"names": [...]}，原来并进 note/steer 读
            # text/summary —— 两个键都不存在，于是这条事件永远渲染成空字符串被丢掉。
            names = data.get("names") or data.get("tools") or []
            if isinstance(names, str):
                names = [names]
            names = [str(x) for x in names if str(x).strip()]
            if names:
                head = names[:6]
                tail = "" if len(names) <= 6 else " 等 %d 个" % len(names)
                # [2026-10-26 专家团实测] 这条**每一步都会来一次**，原来每次都往
                # 对话里塞一条 notice —— 实测连发 4 次对话区 +4 条，一个 20 步的
                # 回合会堆积 20 行进度噪音，把真正的思考/工具结果顶走。
                # 与 `step`/`compact` 同一判据：默认只进状态行/瞬态提示，不进对话；
                # 只有用户明确要看工具详情（show_tool_detail）时才落成消息。
                _sum = "将调用 %d 个工具：%s%s" % (
                    len(names), ", ".join(head), tail)
                st.turn_phase = "thinking"
                st.phase = _sum[:60]
                self._hint(_sum, secs=6)
                if bool(getattr(st, "show_tool_detail", False)):
                    st.msgs.append(V.Msg("notice", _sum))
        elif ev in ("note", "steer"):
            txt = str(data.get("text") or data.get("summary") or "")
            # [2026-11-15 修·工具刷屏] 带 `live` 的 note 是**状态**不是历史：
            # 服务端 turn_budget 每 5 秒报一次「正在等待工具 X（已等 N 秒）」，
            # 旧路径逐条 append，同一件事刷成 9 行只差秒数。这里原地改写
            # 上一张未回结果的工具卡，只占一行、不新增历史；结果回来时
            # 该行转成结果行（见 `_ev_tool`）。
            if data.get("live"):
                self._ev_live_note(data, txt)
                return
            # 服务端 compact 之后还会补一条 ctx.one_line 的 note；与 compact 重复，
            # 而且每步都来，绝不进对话。
            if txt.startswith("[上下文压缩]") or (
                    txt.startswith("上下文 ") and "无需压缩" in txt):
                return
            # [2026-11-07 · P2-06] 插话成功时本地已经用 user 气泡回显过同一条；
            # 服务端在下一个检查点落进 history 后还会回推 `steer`。同一句只
            # 显示一次，避免「正文 + 提示」重复。
            if ev == "steer" and txt and any(
                    m.kind == "user" and m.text == txt
                    for m in st.msgs[-8:]):
                return
            if txt:
                st.msgs.append(V.Msg("notice", txt))
        elif ev == "step":
            # 步号：只在 footer 显示，不进对话（每步一条会把对话顶走）
            try:
                st.step = int(data.get("n") or data.get("step") or 0)
            except (TypeError, ValueError):
                st.step = 0
            if st.step:
                st.phase = "第 %d 步" % st.step
        elif ev in ("arch_start", "arch_step", "arch_note"):
            # [2026-10-25 用户「批准后很长的无动态状态」] arch=xlly 是多段架构：
            # 每段都是一次完整模型调用，中间动辄几十秒。这些事件一直都在发，
            # 但 TUI 没有分支接 → 用户只看到转圈，以为卡死。
            txt = str(data.get("text") or data.get("arch") or "").strip()
            if txt:
                st.phase = txt[:60]
                self._hint(txt, secs=10)
            self.dirty = True
        elif ev == "hotload":
            # 工具/模块热加载结果：属状态，不是对话内容
            changed = data.get("changed")
            failed = data.get("failed")
            if isinstance(changed, (list, tuple, dict)):
                changed = len(changed)
            if isinstance(failed, (list, tuple, dict)):
                failed = len(failed)
            self._hint("热加载：%s（变化 %s / 失败 %s）"
                       % (data.get("text") or data.get("name") or "完成",
                          "?" if changed is None else changed,
                          "?" if failed is None else failed))

    def _ev_connected(self, data) -> None:
        """后端连接结果：装载历史、刷新状态/侧栏、恢复待回答、失败提示。"""
        st = self.st
        self._connecting = False
        st.connecting = False
        self.client = data.get("client")
        st.connected = bool(self.client) and bool(data.get("alive"))
        if st.connected:
            _auto = str(data.get("auto_session") or "")
            self._load_history(data.get("history"))
            self.refresh_status()
            self._maybe_key_hint()
            if _auto:
                # refresh_status 会用服务端 current 覆盖 st.session；
                # 自动接续的会话名必须在它之后落，并以提示告知用户
                st.session = _auto
                self._startup_notice("已自动接续最近会话：%s（%d 段历史）"
                                     % (_auto, len(st.msgs)))
            self.refresh_sidebar()
            # 重连后恢复"还在等回答"的提问/权限确认（Web 端同款）
            # 路由是 POST /v1/chat/ask（见 server/app.py:732，注意不是 GET）
            try:
                _p = self.client.chat_ask_pending()
                _pend = (_p or {}).get("pending") if isinstance(_p, dict) else None
                if _pend:
                    self._open_ask(_pend)
            except Exception:                            # noqa: BLE001
                pass
            # [2026-11-03 续跑可见性] 有残留未完成回合就提示（WebUI 同款能力）
            try:
                self._notice_pending_turn()
            except Exception:                            # noqa: BLE001
                pass
        else:
            err = str(data.get("error") or "").strip()
            if err:
                self._notice("后端启动/连接失败：%s · Ctrl+X R 重试"
                             % _short_err(err, 200))
            else:
                self._notice("后端不可达：检查 XLLY_SERVER，"
                             "或按 Ctrl+X R 重试")
        self.dirty = True

    def _ev_local(self, ev, data) -> None:
        """本地后台任务：轮询完成重绘 / shell 结束回填并恢复输入模式。"""
        st = self.st
        if ev == "_refresh_done":
            # 后台轮询回来了：只是提示重绘，数据已由各 refresh_* 写进 st
            self.dirty = True
        elif ev == "_shell_done":
            # 后台 shell 执行完（见 _shell_worker）：回填结果 + 恢复控制台输入模式
            msg = data.get("msg")
            out = str(data.get("out") or "")
            try:
                rc = int(data.get("rc") or 0)
            except (TypeError, ValueError):
                rc = 1
            self._shell_running = False
            if isinstance(msg, V.Msg) and any(m is msg for m in st.msgs):
                msg.preview = out.rstrip()
                msg.ok = (rc == 0)
                msg.elapsed = float(data.get("elapsed") or 0.0)
                msg.lines_n = len([x for x in out.splitlines() if x.strip()])
            # 子进程（cmd.exe）可能改掉控制台输入模式，导致之后按键/鼠标失效；
            # 这一步必须在主线程做（要动控制台句柄）。
            # [2026-10-21 用户反馈后续] 只重设一次 VT 输入还不够：PTY 实测里
            # 跑完本地 shell 后 Esc/Ctrl+T/Ctrl+O 和滚轮全部失效（输入线程仍在
            # 读，但控制台模式被 cmd.exe 改掉）。这里做三件事：
            #   ① 无条件重设 VT 输入模式（即使进去时是 msvcrt 路径，跑完也要能读字节）；
            #   ② 重新上报鼠标模式（带 1002/1003/1006，滚轮/点击才继续有事件）；
            #   ③ 丢掉解析器里的半截序列/超时状态，不让陈旧缓冲吃掉后续按键。
            try:
                _tm0 = getattr(self, "term", None)
                if _tm0 is not None and getattr(_tm0, "_paste_on", False):
                    _tm0.out.write("\x1b[?2004h")
                    _tm0.out.flush()
            except Exception:                            # noqa: BLE001
                pass
            if WIN:
                try:
                    _ok, _old = _win_set_vt_input()
                    if _ok:
                        _term = getattr(self, "term", None)
                        if _term is not None:
                            _term._vt_in = True
                            _term._mouse_on = True
                            _term._buf = b""
                            _term._esc_t = 0.0
                            _term._drop_seq = False
                except Exception:                        # noqa: BLE001
                    pass
                try:
                    if bool(getattr(st, "mouse", True)):
                        self._set_terminal_mouse(True)
                except Exception:                        # noqa: BLE001
                    pass
            self.dirty = True

    def _ev_cmd(self, ev, data) -> None:
        """本地命令输出 / 提示词优化完成。"""
        st = self.st
        if ev == "_cmd_output":
            cmd = str(data.get("cmd") or "")
            out = str(data.get("out") or "")
            err = str(data.get("error") or "")
            if err:
                self._notice("命令失败：%s" % err)
            if cmd.strip() == "/clear":
                self.st.msgs = []
                self.st.follow = True
                self.st.view_top = 0
            self._show_cmd_output(cmd, out)
            try:
                self.refresh_status()
            except Exception:                            # noqa: BLE001
                pass
        elif ev == "_optimized":
            core = str(data.get("core") or "")
            opt = str(data.get("text") or "")
            self.st.composer = ""
            self.st.cur = 0
            if data.get("error"):
                self._notice("提示词优化失败（%s），按原文发送"
                             % str(data.get("error"))[:60])
                self._start_turn(core)
            elif opt and opt != core:
                self._notice("已优化提示词（%d 字 → %d 字）"
                             % (len(core), len(opt)))
                self._start_turn(opt)
            else:
                self._start_turn(core)

    def _ev_final(self, ev, data) -> None:
        """回合收尾：final 兜底正文；end/_done 复位状态并自动续下一轮。"""
        st = self.st
        if ev == "final":
            # 回合收尾。后端 final.content 是**全文**，正常流式时已经通过 content
            # 落过屏，再追加一遍就会重复。只有「本轮一条 assistant 正文都没有」
            # （例如只剩工具调用、或流式丢帧）时才用它兜底。
            body = str(data.get("content") or data.get("text") or "")
            have = (self._turn_asst is not None
                    and any(x is self._turn_asst for x in st.msgs))
            if body and not have:
                st.msgs.append(V.Msg("assistant", body, ts=time.time()))
                self._turn_asst = st.msgs[-1]
        elif ev in ("end", "_done"):
            # [2026-11-07 · 第二步：按身份收尾] 不再有 `_end_permits` /
            # `_stale_done_left` 这类计数账本 —— 计数回答不了「这是谁的收尾」。
            # 每个回合在 `_start_turn` 里定格一个发起序号 `_turn_seq`：
            #   · `_done` 由 `_worker` 入队时带上 `_seq`，序号即身份；
            #   · 终局 `end` 只带 turn_id，用 `_turn_owner`（turn_id -> 序号）
            #     反查身份。
            _tid = str((data or {}).get("turn_id") or "")
            _cur = int(getattr(self, "_turn_seq", 0) or 0)
            if ev == "_done":
                # P1-01：中断后立刻起新回合，旧 worker 迟到的 `_done` 序号
                # 对不上新回合，绝不能再复位 running / 放行下一条排队消息。
                if "_seq" in (data or {}) and \
                        int((data or {}).get("_seq") or 0) != _cur:
                    return
                # 第二道身份闸：`_done` 带着 turn_id 且与新回合不同 —— 这是
                # 上一个回合的线程在收尾（`_seq` 缺失时的兜底判断）。
                if _tid and self.turn_id and _tid != self.turn_id:
                    return
            else:
                # 服务端流里有两个 `end`，必须分开处理，不能把「缺归属信息」
                # 一律当非法：
                #   1) 不带 turn_id —— agent 层收尾（agent/loop.py 的
                #      `_emit(hook, "end", ...)`，服务端真实会发）。它不是本回合
                #      终局：只清「回合已收尾却还挂着的待审批面板」，收尾与
                #      放行**明确移交**给带 turn_id 的终局 `end`；后者缺席时由
                #      `_done` 兜底。
                #   2) 带 turn_id —— routes_chat 的终局，唯一能证明「这一回合
                #      真的收尾了」的事件。明确属于别的回合就拒绝。
                if not _tid:
                    # [P2-03] agent 层收尾没有回合身份：只清「确实属于当前
                    # 回合」的待答面板；证明不了归属就不动（真正的终局
                    # end/_done 会带身份来清，别把别的回合的提问误杀）。
                    # 两种归属可证：
                    #   1) 面板自带 turn_id 且等于当前回合；
                    #   2) 面板与当前都没有回合（mode_job / 无 chat 回合的
                    #      审批），此时场上不存在「别的回合」，清它是安全的。
                    _a = getattr(self, "_ask", None) or {}
                    _atid = str(_a.get("turn_id") or "")
                    _curtid = str(getattr(self, "turn_id", "") or "")
                    if _a and ((_atid and _atid == _curtid)
                               or (not _atid and not _curtid)):
                        self._clear_ask()
                    # [2026-11-08 产品策略] 本轮因"真需要人判断"暂停：记下
                    # 判据，交给 `_goal_light_next` 停止自动续轮并告诉用户
                    # 停在哪、为什么、可选什么。
                    if (str((data or {}).get("status") or "") == "needs-decision"
                            and getattr(self, "_goal_light_on", False)):
                        _dec = (data or {}).get("decision")
                        self._goal_light_decision = (
                            dict(_dec) if isinstance(_dec, dict) else {})
                    return
                if self.turn_id and _tid != self.turn_id:
                    return                   # 明确属于别的回合，不复位本回合
                _owner = (getattr(self, "_turn_owner", None) or {})
                if _tid in _owner and int(_owner[_tid]) != _cur:
                    # `self.turn_id` 还停在上一回合、新一轮 chat 尚未返回：
                    # 这条终局属于更早的发起，按身份拒绝（P1-01 的 end 侧）。
                    return
            # 同一回合只收尾一次：终局 `end` 收过之后，紧随的 `_done` 只销账，
            # 不再重复复位、也不再重复 `_drain_pending()`（P2-06 并发回合）。
            _closed = set(getattr(self, "_turn_closed", None) or ())
            if _tid and _tid in _closed:
                _closed.discard(_tid)
                self._turn_closed = _closed
                return
            if _tid:
                _closed.add(_tid)
                while len(_closed) > 16:
                    _closed.pop()
                self._turn_closed = _closed
            self.running = False
            st.streaming = False
            self._interrupted = False
            self._turn_reasoning = None
            # [P2-03] 只清本回合的提问；别的回合/排队项保留（见 _clear_ask_for）
            self._clear_ask_for(_tid)
            # [2026-10-26] 这里是「正常完成」的收敛点：notify.on_done 只控这一路，
            # 出错/等待回答（上方 error / ask_user 分支）不受它影响。
            self._ring(done=True)
            self._stamp_meta()
            self._drain_pending()
            # [2026-10-31] 回合结束强制刷一次，别让上下文进度条停在旧值
            try:
                self.refresh_status()
            except Exception:                            # noqa: BLE001
                pass
            # [2026-10-27 新增·轻量目标模式] 回合正常结束 -> 自动续下一轮
            self._goal_light_next()
            if st.msgs and st.msgs[-1].kind == "thinking":
                st.msgs[-1].expanded = False

    def _usage(self, data):
        t = self.st.tokens
        try:
            prompt = int(data.get("prompt") or data.get("prompt_tokens") or 0)
            comp = int(data.get("completion") or data.get("completion_tokens") or 0)
            hit = int(data.get("cache_hit") or 0)
            miss = int(data.get("cache_miss") or 0)
        except (TypeError, ValueError):
            return
        if prompt:
            t["prompt"] = prompt
        if comp:
            t["completion"] = comp
        if hit + miss:
            t["cache_pct"] = 100.0 * hit / float(hit + miss)
        # [2026-10-31 修·用户实测「上下文进度条不实时」] usage 每步都来，但
        # 上下文占用只有 status 接口给。300ms 去抖拉一次，回合收尾再强制刷新。
        _now = time.time()
        if _now - float(getattr(self, "_ctx_pull_ts", 0.0) or 0.0) >= 0.3:
            self._ctx_pull_ts = _now
            try:
                self.refresh_status()
            except Exception:                            # noqa: BLE001
                pass

    # ── 输入 ──

