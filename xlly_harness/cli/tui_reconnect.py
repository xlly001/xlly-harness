# -*- coding: utf-8 -*-
"""TUI 断线/重启恢复：回合接续、会话消息回填、退避静默。

[2026-10-22 · 自重启链路] 现场：Windows TUI 在自重启后显示红色
「turn not found」错误卡，然后一直停在等待后端重启，上一轮对话也从界面上
消失。后端侧由 restart-core 修；这里负责界面层三条：

  1. 旧回合丢了不甩错误卡：调 `cli/session.resubscribe` 接上服务端续跑
     的回合（on_idle 继续正常跑），最多 2 次防死循环；
  2. 接上之后从服务端会话记录补回对话（按签名去重，不重复插入）；
  3. 全屏界面里不许裸 print：本进程的 client 退避一律静默，提示走 footer。

`cli/tui_loop.py` 只保留事件消费与调用点；纯 mixin（不反向 import
tui_loop）。依赖约定：方法跑在 `tui_loop.App` 上，`st / client / events /
dirty / _hint / _ring / _clear_ask / _load_history` 均由 App 提供。
"""
from __future__ import annotations

import json
import threading
import time

from . import tui_app as V
from .tui_events import tag_stream_event

#: 旧回合随后端重启消失时的识别标记（客户端/服务端两种措辞都兜住）
TURN_LOST_MARKERS = (
    "turn not found", "turn_not_found", "no such turn",
    "回合不存在", "回合已丢失", "回合丢失",
)
#: 断流/后端空窗：值得重连后接续（模型侧网络错误不在此列，那是配置问题）
STREAM_LOST_MARKERS = (
    "网络错误", "后端未就绪", "后端响应超时", "connection refused",
    "connection reset", "remote disconnected", "badstatusline",
    "timed out", "http 502", "http 503", "http 504",
)


def _turn_lost_error(msg):
    """这条流错误是否属于「旧回合丢了/后端断了，值得重连接续」。"""
    low = str(msg or "").lower()
    return any(k in low for k in TURN_LOST_MARKERS) or any(
        k in low for k in STREAM_LOST_MARKERS)


class ReconnectMixin:
    """回合接续（session.resubscribe）+ 会话消息恢复 + client 退避静默。"""

    def _quiet_client(self, client=None):
        """让本 TUI 进程的 client 退避静默（全屏备用屏里裸 print 会踩坏渲染）。

        只给**这个实例**的 `_req` 包一层默认 `quiet=True`，不改
        `client/api.py` 的公共默认值——CLI/Web 等其它调用方行为不变。
        测试/嵌入的假客户端 `_req` 可能没有 quiet 参数：按签名判断，
        不支持就保持原样（不凭空增加 TypeError）。
        """
        c = client if client is not None else self.client
        if c is None or getattr(c, "_tui_quiet_req", False):
            return c
        orig = getattr(c, "_req", None)
        if not callable(orig):
            return c
        try:
            import inspect
            _params = inspect.signature(orig).parameters
            if "quiet" not in _params and not any(
                    p.kind == inspect.Parameter.VAR_KEYWORD
                    for p in _params.values()):
                return c
        except Exception:                                    # noqa: BLE001
            return c

        def _req_quiet(*args, **kwargs):
            kwargs.setdefault("quiet", True)
            return orig(*args, **kwargs)

        try:
            c._req = _req_quiet
            c._tui_quiet_req = True
        except Exception:                                    # noqa: BLE001
            pass
        return c

    def _resub_log(self, text):
        """后台线程里记一条接续日志：排队给主线程渲染成 footer 提示。"""
        t = str(text or "").strip()
        if t:
            self.events.put(("_resub_notice", {"text": t}))

    # ── [2026-11-03 续跑可见性] 连接后发现残留未完成回合 ─────────────
    # WebUI 早就有 banner + 续跑按钮；TUI 此前只在"回合进行中丢流"时自动
    # resubscribe，**启动时**的 pending turn 完全不提示（用户以为任务没了）。
    def _pending_turn_info(self):
        """查 /v1/turns/pending；有残留回合返回 turn dict，否则 None。"""
        try:
            if self.client is None:
                return None
            p = self.client.pending_turn()
        except Exception:                                    # noqa: BLE001
            return None
        if isinstance(p, dict) and p.get("pending"):
            t = p.get("turn")
            return t if isinstance(t, dict) else {"turn_id": p.get("turn_id")}
        return None

    def _notice_pending_turn(self):
        """启动时提示可续跑的回合（不自动续跑：让用户显式 /turn resume）。"""
        t = self._pending_turn_info()
        if not t:
            return False
        self._pending_turn = t
        task = str(t.get("task") or t.get("text") or "")[:80]
        step = t.get("step")
        self._notice("发现未完成回合（步骤 %s）：%s · 输入 /turn resume 接续"
                     % (step if step is not None else "?", task or "（无任务摘要）"))
        return True

    def _resume_pending_turn(self):
        """接续残留回合并在后台订阅事件流（失败如实提示，不假装成功）。"""
        if getattr(self, "running", False):
            self._notice("当前回合进行中，先等它结束再续跑")
            return
        t = self._pending_turn_info()
        if not t:
            self._notice("没有可续跑的回合")
            return
        tid = str(t.get("turn_id") or "")
        self.running = True
        self._turn_mode = str(getattr(self.st, "agent_mode", "build") or "build")
        self.st.streaming = True
        self.st.stream_t0 = time.time()
        self.dirty = True
        self._notice("正在接续未完成回合%s…" % (("：%s" % tid) if tid else ""))
        # [2026-11-07 会话隔离] 接续请求发出时的会话归属：若这期间用户切走，
        # 后台线程里的失败提示不能落到新会话上。
        tag = self._now_tag()

        def _w():
            try:
                r = self.client.resume_turn(tid) if tid else {}
                if not isinstance(r, dict) or r.get("error"):
                    self.events.put(("error", tag_stream_event(
                        {"error": "接续失败：%s"
                                  % ((r or {}).get("error") or r)}, *tag)))
                    return
                if not r.get("resumed"):
                    self.events.put(("error", tag_stream_event(
                        {"error": "接续未生效：%s"
                                  % (r.get("reason")
                                     or "服务端未返回 resumed")}, *tag)))
                    return
                ntid = str(r.get("turn_id") or tid)
                if not ntid:
                    self.events.put(("error", tag_stream_event(
                        {"error": "接续未生效：缺少 turn_id"}, *tag)))
                    return
                self.turn_id = ntid
                # 接续也带上「发起时」的会话归属：后台线程里再算一次当前代次
                # 会把切走后的身份当成发起身份。
                self._stream_turn(ntid, tag)
            except Exception as e:                           # noqa: BLE001
                self.events.put(("error", tag_stream_event(
                    {"error": "接续异常：%s" % e}, *tag)))
            finally:
                self.events.put(("_done", {}))

        threading.Thread(target=_w, daemon=True).start()

    def _resubscribe_turn(self, old_turn_id="", tag=None):
        """旧回合丢失后接上服务端续跑回合，返回新 turn_id（失败返回 ""）。

        契约实现由 `cli/session.resubscribe` 提供（内含 reconnect +
        active_turns + pending_turn/resume_turn）。这里只做界面适配：
        日志转 footer、成功后补拉会话历史交给主线程合并。

        [2026-11-07 会话隔离] `tag` 是调用方（`_stream_turn`）为本流算出的
        `(session, epoch)`：重放事件必须带同一归属，否则旧会话的重连结果会
        被当成当前会话的（例如把 turn_id 改回旧回合、把旧历史灌进新视图）。

        [2026-11-07 · P2-14 修·跨会话后门] 接续的**发起会话**是硬约束：
          · `tag[0]` 就是发起时会话，显式传给 `session.resubscribe`，
            让它只挑这个会话的回合（不给它退回「第一个」的机会）；
          · 返回值再校验一次 `session` —— 对不上就拒绝，不把别人的回合
            当成本会话渲染，并通过 `_resub_reject` 把原因交给 `_stream_loop`
            的 `_resub_failed` 明确告知用户；
          · 已切走的旧流（epoch<0）没有「发起会话」可说，直接不接续。
        """
        expect = str(tag[0]) if tag else ""
        self._resub_reject = ""
        if tag and int(tag[1]) < 0:
            self._resub_reject = ("该回合属于已经切走的会话，已拒绝接续；"
                                  "请回到原会话重新发送上一条。")
            return ""
        try:
            from . import session as _session
        except Exception as e:                               # noqa: BLE001
            self._resub_log("客户端会话模块不可用：%s" % e)
            return ""
        fn = getattr(_session, "resubscribe", None)
        if not callable(fn):
            self._resub_log("客户端自动接续未就绪（session.resubscribe 缺失）")
            return ""
        self._resub_log("这一轮已随后端重启丢失，正在重连并接续…")
        kw = {"log": self._resub_log}
        try:
            import inspect
            if "expected_session" in inspect.signature(fn).parameters:
                kw["expected_session"] = expect
        except Exception:                                    # noqa: BLE001
            pass
        try:
            r = fn(self.client, old_turn_id, **kw) or {}
        except Exception as e:                               # noqa: BLE001
            self._resub_log("接续回合失败：%s" % e)
            return ""
        tid = str((r or {}).get("turn_id") or "")
        got = str((r or {}).get("session") or "")
        if expect and got and got != expect:
            # 第二道闸：即使接续实现退回了别的会话，也不许进本会话视图。
            self._resub_reject = (
                "接续到的回合属于会话「%s」，不是发起会话「%s」；"
                "已拒绝接续，未把它当成本会话输出。" % (got, expect))
            self._resub_log(self._resub_reject)
            return ""
        if not tid:
            return ""
        _sub = {"turn_id": tid, "how": str(r.get("how") or "")}
        self.events.put(("_resubscribed",
                         tag_stream_event(_sub, *tag) if tag else _sub))
        # 重连后恢复会话消息：HTTP 在后台线程拉，合并渲染在主线程做（去重）
        hist = None
        try:
            # [P2-15] 重连恢复也用本界面自己的会话名，不落到服务端 current。
            hist = self.client.history(self.st.session)
        except Exception:                                    # noqa: BLE001
            hist = None
        if isinstance(hist, dict):
            _hist = {"history": hist}
            self.events.put(("_history_restore",
                             tag_stream_event(_hist, *tag) if tag else _hist))
        return tid

    def _now_tag(self):
        """当前会话的归属快照 `(session, epoch)`（不做旧回合判定）。"""
        return (str(getattr(self.st, "session", "") or ""),
                int(getattr(self, "_sess_epoch", 0) or 0))

    def _stream_tag(self, turn_id, ticket=None):
        """算出本流事件的会话归属 `(session, epoch)`。

        [2026-11-07 · 第二步：按身份，不按数量] `ticket` 是**发起这一流时**
        `_now_tag()` 的快照，由 `_start_turn` 算好随 worker 参数传下来。
        只有 ticket 的代次与当前代次相同，才认作当前会话的流。

        之前这里用 `_stale_stream_pending` 计数消费：切走时记「欠 1 条」，
        谁的流先到谁领走。于是新会话刚起的流会先把旧账领走 —— 新流被标成
        过期（整轮不渲染），旧流反而按当前会话渲染（旧输出灌进新视图）。
        计数回答不了「这是谁的」，代次可以：每次切会话 `_sess_epoch` 都递增。

        正常流用当前会话名 + 当前代次；代次在切换时递增，所以「切走再切回
        同名会话」也不会把旧流的迟到分片认成当前会话的。
        """
        tid = str(turn_id or "")
        stale = False
        stale_turns = getattr(self, "_stale_turns", None)
        if isinstance(stale_turns, set) and tid and tid in stale_turns:
            stale_turns.discard(tid)
            stale = True
        if not stale and ticket is not None:
            try:
                stale = int(ticket[1]) != int(
                    getattr(self, "_sess_epoch", 0) or 0)
            except (TypeError, ValueError, IndexError):
                stale = False
        if stale:
            # 旧 worker 迟到的 chat 响应会把 st.session 覆盖回旧会话名，纠正回来
            tgt = str(getattr(self, "_session_target", "") or "")
            if tgt:
                try:
                    self.st.session = tgt
                except Exception:                        # noqa: BLE001
                    pass
            if tid and str(getattr(self, "turn_id", "") or "") == tid:
                self.turn_id = ""
            return ("", -1)
        return self._now_tag()

    def _stream_turn(self, turn_id, ticket=None):
        """订阅一个回合的事件流；旧回合丢失/断流时接续后继续订阅。

        只被 `_worker`（后台线程）调用：所有界面改动都通过 events 队列。
        本方法负责「这条流属于哪个会话」的标记；真正的拉流循环在
        `_stream_loop`，两者拆开是为了让归属判定保持单一入口。

        `ticket` 是发起时的 `(session, epoch)` 快照：归属判定必须用**发起时**
        的身份，不能用线程真正跑起来时的当前身份（那正是旧流能被认成新会话的
        原因）。
        """
        tag = self._stream_tag(turn_id, ticket)
        self._stream_loop(turn_id, tag)

    def _stream_loop(self, turn_id, tag):
        """拉流主循环：每条事件都带上调用方算好的会话归属。"""
        cur_tid = turn_id
        resub_left = 2
        while True:
            _lost = ""
            try:
                from ..client.api import stream_of as _stream_of
                for ev, data in _stream_of(self.client)(cur_tid, timeout=1800):
                    if ev == "error":
                        _msg = str((data or {}).get("error") or "")
                        if resub_left > 0 and _turn_lost_error(_msg):
                            _lost = _msg
                            break
                        self.events.put(("error", tag_stream_event(
                            {"error": _msg}, *tag, turn=cur_tid)))
                        return
                    self.events.put((ev, tag_stream_event(
                        data if isinstance(data, dict) else {}, *tag,
                        turn=cur_tid)))
            except Exception as e:                           # noqa: BLE001
                _msg = "%s: %s" % (type(e).__name__, e)
                if resub_left > 0 and _turn_lost_error(_msg):
                    _lost = _msg
                else:
                    self.events.put(("error", tag_stream_event(
                        {"error": _msg}, *tag, turn=cur_tid)))
                    return
            if not _lost:
                return
            resub_left -= 1
            _new_tid = self._resubscribe_turn(cur_tid, tag=tag)
            if not _new_tid:
                # [P2-14] 拒绝接续（跨会话/已切走）时把具体原因带给用户，
                # 不要笼统说「没有可接续的回合」。
                _why = str(getattr(self, "_resub_reject", "") or "")
                self._resub_reject = ""
                self.events.put(("_resub_failed", tag_stream_event({
                    "text": _why or ("本轮随后端重启丢失（%s），"
                                     "且没有可接续的回合。" % _lost[:120])},
                    *tag)))
                return
            cur_tid = _new_tid
            if int(tag[1]) >= 0:
                self.turn_id = _new_tid

    def _pump_special(self, ev, data):
        """消费接续/恢复相关事件；返回 True 表示已在 TUI 层处理完。"""
        data = data if isinstance(data, dict) else {}
        # [2026-11-07 会话隔离] 重连重放的事件同样先判归属：旧会话的接续/历史
        # 回填不能改当前会话的 turn_id，也不能灌进当前视图。丢弃即视为已消费。
        if not self._ev_owned(data):
            return True
        if ev == "_resub_notice":
            self._hint(str(data.get("text") or ""), secs=6)
            return True
        if ev == "_resubscribed":
            self.turn_id = str(data.get("turn_id") or self.turn_id or "")
            self.st.streaming = True
            self._hint("本轮随重启丢失，已接上续跑回合", secs=8)
            self.dirty = True
            return True
        if ev == "_history_restore":
            try:
                self._restore_transcript(data.get("history"))
            except Exception:                                # noqa: BLE001
                pass
            return True
        if ev == "_resub_failed":
            self._resub_failed(str(data.get("text") or ""))
            return True
        if ev == "_connected":
            # 连接成功后立刻让本进程的 client 静默退避（全屏界面不许裸 print）
            self._quiet_client(data.get("client") or self.client)
            return False
        return False

    def _history_to_msgs(self, hist):
        """把服务端 history 转成消息列表，但**不改**当前对话区（临时借道 _load_history）。"""
        saved = self.st.msgs
        try:
            self.st.msgs = []
            self._load_history(hist)
            return list(self.st.msgs)
        finally:
            self.st.msgs = saved

    @staticmethod
    def _msg_sig(m):
        """消息去重签名：同类同文本算同一条；工具按名字+参数区分。"""
        kind = str(getattr(m, "kind", "") or "")
        if kind == "tool":
            try:
                args = json.dumps(getattr(m, "args", {}) or {},
                                  sort_keys=True, ensure_ascii=False)
            except Exception:                                # noqa: BLE001
                args = str(getattr(m, "args", ""))
            return ("tool", str(getattr(m, "name", "")), args)
        return (kind, str(getattr(m, "text", "") or ""))

    def _restore_transcript(self, hist):
        """重连/重订阅后用服务端会话记录补齐对话区（按签名去重，不重复插入）。"""
        if not isinstance(hist, dict):
            return 0
        loaded = self._history_to_msgs(hist)
        if not loaded:
            return 0
        cur = list(self.st.msgs or [])
        if not cur:
            self.st.msgs = loaded
            self.st._line_cache.clear()
            self.st.follow = True
            self.st.view_top = 0
            self._hint("本轮随重启丢失，已接上续跑回合；"
                       "并从服务端会话记录恢复 %d 条消息" % len(loaded))
            self.dirty = True
            return len(loaded)
        # 服务端历史按顺序匹配；界面上多出来的（当前回合的实时输出）保留在末尾
        srv_sigs = [self._msg_sig(m) for m in loaded]
        extras = []
        j = 0
        for m in cur:
            s = self._msg_sig(m)
            try:
                k = srv_sigs.index(s, j)
            except ValueError:
                extras.append(m)
                continue
            j = k + 1
        merged = loaded + extras
        if ([self._msg_sig(m) for m in merged]
                == [self._msg_sig(m) for m in cur]):
            return 0                       # 界面已包含会话全部内容：不重排、不闪
        self.st.msgs = merged
        self.st._line_cache.clear()
        self.st.follow = True
        self.st.view_top = 0
        self._hint("本轮随重启丢失，已接上续跑回合；"
                   "并从服务端会话记录恢复对话（共 %d 条）" % len(merged))
        self.dirty = True
        return len(merged)

    def _resub_failed(self, text):
        """确实没有可接续回合：给可操作的提示（不用红色错误卡、不空转）。"""
        self.running = False
        self.st.streaming = False
        self._interrupted = False
        self._turn_reasoning = None
        self._clear_ask()
        self.st.msgs.append(V.Msg(
            "warn",
            (text or "本轮随后端重启丢失，且没有可接续的回合。")
            + "\n输入框已放回上一条消息：Enter 重新发送即可继续。"))
        # 把上一条用户消息放回输入框：用户不用翻记录重打
        last = str(getattr(self, "_last_user_text", "") or "")
        if last and not str(getattr(self.st, "composer", "") or "").strip():
            self.st.composer = last
            self.st.cur = len(last)
        self._hint("没有可接续的回合：重新发送上一条即可继续", secs=10)
        self._ring()
        self.dirty = True
