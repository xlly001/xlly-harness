# -*- coding: utf-8 -*-
"""TUI 回合生命周期：发起 / 后台 worker / 中断。

[2026-11-07 第七十刀·拆模块] 自 `cli/tui_loop.py` 迁出（先搬后改：行为零变更）。
`tui_loop.py` 已到 1192 行、棘轮 1197，塞不进下一步「回合/流的归属账本」
改造；这里把**一整块内聚职责**搬出来：

  `_start_turn`  发起回合（回显、排队/插话分流、开 worker）
  `_worker`      后台线程：`client.chat` → `_stream_turn`
  `interrupt`    Esc：服务端中断 + 本地状态收尾

依赖约定：方法跑在 `tui_loop.App` 上，`st / client / events / dirty /
_notice / _notice / _save_history / _stream_turn / _goal_interrupt ...`
由 App 或其它的 mixin 提供；本模块不反向 import `tui_loop`（否则成环）。
"""
from __future__ import annotations

import threading
import time

from . import tui_app as V


class TurnMixin:
    """回合发起 / 后台 worker / 中断。"""

    def _start_turn(self, text, display_text=None):
        # [2026-10-27 修·目标模式"啥都没有"的根因] 目标引擎在跑时，用户再发一条消息，服务端会为同一个 session 开新 turn 顶掉旧 turn；旧回合的 hook 读到 `turn.stop.is_set()` 就抛 KeyboardInterrupt（routes_chat.py:249），终局 status=interrupted；goal 引擎把它判成"用户中断"→ 落 PAUSED 且不再自我发送。表现就是：切到 Goal 发一句，界面没动静，用户以为没生效又发一句，恰好把引擎打死。这里显式挡住，要停请按 Esc（走 _goal_interrupt）。
        if str(getattr(self, "_goal_jid", "") or "").strip():
            self._notice("目标模式执行中：按 Esc 停止后再发新消息")
            return
        images = list(getattr(self, "_pending_images", []) or [])
        if self.running and images:
            self._notice("回合进行中，图片先保留；本轮结束后再发")
            return
        self._pending_images = []
        self.st.attach_count = 0
        self.st.composer = ""
        self.st.cur = 0
        self._composer_undo = []
        self._composer_redo = []
        self.st.ph_idx = int(getattr(self.st, "ph_idx", 0)) + 1
        self.dirty = True
        if self.running:
            # [2026-11-07 · 第三步] 先决定「插话 / 排队」，**再**回显。
            # 改前是「先回显、后判断」：steer 抛异常转排队时这条消息已经进过
            # `st.msgs` 和 `history`，等回合结束排队回放再回显一次 —— 同一句话
            # 两个气泡、history 写两遍。现在回显只发生在消息**确定被接受**时。
            if self.turn_id and self.client is not None:
                try:
                    _r = self.client.steer(self.turn_id, text)
                    # [P2-06] 服务端拒收（回合收尾中/已结束）时返回 error：
                    # 以前无视返回值照回声「已插话」，消息其实没投递。
                    if isinstance(_r, dict) and _r.get("error"):
                        raise RuntimeError(str(_r["error"]))
                except Exception:                        # noqa: BLE001
                    # 拒收/失败就落到下面的排队分支；提示复用既有的
                    # 「已排队（回合结束后自动发送）」，不新增界面文案。
                    pass
                else:
                    self._echo_user(text, display_text, images)
                    self._notice("↳ 已插话：%s" % text[:60])
                    self.dirty = True
                    return
            # 排队：只记文本，回显与 history 都留给回合结束后的回放（只回显一次）。
            self.pending.append(text)
            self.st.queued = len(self.pending)
            self._notice("已排队（回合结束后自动发送）：%s" % text[:60])
            self.dirty = True
            return
        # [P2-05] 离线不能「先回显、再丢弃」：气泡与 history 已经写进去之后
        # 才判 client is None，用户看到的是一条永远不会发出去的消息。
        # 改成先判连接：离线时把文本/图片放回输入框，一处状态都不推进。
        if self.client is None:
            self.st.composer = str(
                display_text if display_text is not None else text)
            self.st.cur = len(self.st.composer)
            self._pending_images = images
            self.st.attach_count = len(images)
            self._notice("后端未连接，先运行 xlly-server")
            self.dirty = True
            return
        # 真正发起：消息确定被接受，回显一次。
        self._echo_user(text, display_text, images)
        self._turn_reasoning = None
        self._turn_asst = None          # 新回合：final 兜底要能重新生效
        self._interrupted = False
        self._interrupt_requested = False
        # [2026-11-07 · 第二步] 这一回合的「身份」在这里定格：
        #   `_turn_seq` 是发起序号 —— 中断后立刻起新回合时，旧 worker 迟到的
        #   `_done` 带着旧序号，收尾判定据此拒绝（P1-01）；
        #   `ticket` 是发起时的 `(session, epoch)` —— 流归属按它判定，
        #   后台线程晚启动也不会被当成新会话的流。
        self._turn_seq = int(getattr(self, "_turn_seq", 0) or 0) + 1
        ticket = self._now_tag()
        _seq = self._turn_seq
        self.running = True
        self._turn_mode = str(self.st.agent_mode or "build")
        self.st.streaming = True
        self.st.stream_t0 = time.time()
        # 新回合：清掉上一回合的活动量，否则状态行会显示旧字数
        self.st.turn_reasoning_chars = 0
        self.st.turn_content_chars = 0
        # [2026-11-04] 吞吐滑窗/累计也必须归零：否则新回合头几秒会显示
        # 上一回合残留的 ≈N tok/s（gen_tps 只按滑窗算，不清就直接拿旧样本）。
        self.st.turn_tokens = 0.0
        self.st.turn_tokens_buf = []
        self.st.last_event_ts = 0.0
        # [2026-10-26] 回合阶段由事件侧单一赋值；开局=等首个响应
        self.st.turn_phase, self.st.first_event_ts, self.st.phase = (
            "waiting_first", 0.0, "")
        self.st.tool_t0 = 0.0
        self.st.tool_name = ""
        threading.Thread(target=self._worker, args=(text, images, _seq, ticket),
                         daemon=True).start()

    def _echo_user(self, text, display_text=None, images=None):
        """回显一条用户消息并写输入历史 —— **每条输入只调用一次**。

        三种归宿都走这里：插话成功、立刻发起、排队后回放。回显与写 history
        必须同源，否则「先回显后判断」会在插话失败转排队时回显两次。
        """
        if str(text or "").strip():
            self.history.append(text)
            self._save_history()
            self.hist_pos = len(self.history)
            self._last_user_text = str(text)
        shown = display_text if display_text is not None else text
        self.st.msgs.append(V.Msg("user", shown, ts=time.time()))
        if images:
            self._notice("已随消息附加 %d 张图片" % len(images))

    def _note_turn_owner(self, turn_id, seq):
        """登记「这个 turn_id 属于第几次发起」。

        终局 `end` 只带 turn_id、不带发起序号；而中断后立刻起新回合时
        `self.turn_id` 还停在旧回合（新一轮 chat 尚未返回）。没有这张表，
        旧回合的 `end` 就会被当成本回合的收尾（P1-01）。
        """
        tid = str(turn_id or "")
        seq = int(seq or 0)
        if not tid or not seq:
            return
        own = dict(getattr(self, "_turn_owner", None) or {})
        own[tid] = seq
        while len(own) > 16:
            own.pop(next(iter(own)))
        self._turn_owner = own

    def _worker(self, text, images=None, seq=0, ticket=None):
        tid = ""
        try:
            # [2026-11-08 产品策略] 轻量目标模式的回合必须带 goal_auto：
            # 命中"真需要人判断"的判据时要暂停并把选择权交给用户，
            # 而不是静默拒绝该条后继续跑下一轮。
            r = self.client.chat(
                text, images=images or None,
                goal_auto=bool(getattr(self, "_goal_light_on", False)))
            if not isinstance(r, dict) or r.get("error"):
                self.events.put(("error", {"error": str(r)}))
                return
            tid = str(r.get("turn_id") or "")
            self.turn_id = tid
            self._note_turn_owner(tid, seq)
            # [2026-10-19] Esc 可能早于 turn_id 到达（chat 还没返回）：这里补发中断，
            # 否则界面停了、服务端还在跑（提示说"已停"就是假的）。
            if self._interrupt_requested and self.turn_id and self.client is not None:
                self._interrupt_requested = False
                try:
                    self.client.interrupt(self.turn_id)
                except Exception:                            # noqa: BLE001
                    pass
            if r.get("session"):
                self.st.session = str(r["session"])
            # [2026-10-22 · 自重启链路] 旧回合丢失/断流时接上服务端续跑回合
            # （实现在 tui_reconnect.ReconnectMixin，事件仍走本队列）。
            self._stream_turn(self.turn_id, ticket)
        except Exception as e:                               # noqa: BLE001
            self.events.put(("error", {"error": str(e)}))
        finally:
            # [2026-11-07 · 第二步] `_done` 必须带归属：发起序号是这次线程的
            # 身份，turn_id 让它可以和终局 `end` 配对（同一回合只收尾一次）。
            self.events.put(("_done", {"turn_id": tid,
                                       "_seq": int(seq or 0)}))

    def interrupt(self):
        # 目标模式：Esc = 请求引擎停止（实现在 tui_goal._goal_interrupt）
        try:
            self._goal_interrupt()
        except Exception:                                    # noqa: BLE001
            pass
        if not self.running:
            return
        self._interrupt_requested = True
        sent = False
        try:
            if self.client is not None and self.turn_id:
                self.client.interrupt(self.turn_id)
                sent = True
        except Exception:                                    # noqa: BLE001
            pass
        self._interrupt_requested = not sent
        self.running = False
        self.st.streaming = False
        self._interrupted = True
        self._turn_reasoning = None
        if sent:
            self._notice("已中断（回合已停在服务端）")
        else:
            self._notice("已请求中断（回合启动后立即停止）")
