# -*- coding: utf-8 -*-
"""TUI 会话隔离测试：流式中切会话后，旧会话不得污染新会话。

[2026-11-07 新增] 现场缺陷（会丢数据）：
  1. 流式进行中切到 B，B 里发消息被 `_start_turn` 的 `if running: steer()`
     插进 A 的旧回合 —— 新消息发错会话；
  2. A 的迟到分片续写到 B 视图最后一条 assistant 上，旧 `_done` 还会把 B 的
     `running` 复位，B 看上去"自己停了"。

修法（只动 tui_session_ops / tui_events / tui_reconnect / tui_turn）：
  - 切会话清运行态（running / turn_id / 流式阶段 …），steer 分支自然不命中；
  - 流式事件入队时打上客户端归属标记 (session, epoch)，渲染前判定归属；
  - [2026-11-07 · 第二步] 归属一律按**身份**：`_start_turn` 定格发起序号
    `_turn_seq` 与代次快照 ticket；`_done` 带 `_seq`、终局 `end` 用
    `_turn_owner`（turn_id -> 序号）反查。计数配额（`_stale_done_left` /
    `_stale_stream_pending` / `_end_permits`）已删除。

运行：python tests/tui_session_isolation_test.py
"""
import io
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.cli import tui_app as V  # noqa: E402
from xlly_harness.cli import tui_loop as L  # noqa: E402
from xlly_harness.cli.tui_events import tag_stream_event  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("  [ok] " + name)
        return True
    FAILS.append(name)
    print("  [FAIL] %s %r" % (name, detail))
    return False


class FakeClient:
    """只实现 App 路径会用到的方法；不调真实 HTTP。"""

    def __init__(self):
        self.chats = []
        self.steers = []
        self.switched = []
        self.events = []

    def chat(self, text, session=None, images=None, goal_auto=False):
        self.chats.append((text, session, images))
        return {"ok": True, "turn_id": "t-new", "session": session or "B"}

    def stream(self, turn_id, timeout=600, poll_interval=0.2, on_idle=None):
        for ev, data in list(self.events):
            yield ev, data

    def steer(self, turn_id, text):
        self.steers.append((turn_id, text))
        return {"ok": True}

    def switch_session(self, name):
        self.switched.append(name)
        return {"ok": True}

    def history(self, name=None):
        return {"msgs": []}

    def status(self, retries=None):
        return {"model": "M", "session": "B", "workspace": "ws",
                "tokens": {"prompt": 10}}


class FakeTerm:
    def __init__(self):
        self.frames = []
        self.out = io.StringIO()
        self.mouse = True
        self.cursor_style = "block"

    def size(self):
        return (100, 30)

    def enter(self):
        pass

    def set_mouse(self, on):
        pass

    def set_cursor_style(self, style, blink=True):
        pass

    def clear(self):
        pass

    def leave(self):
        pass

    def read_key(self, timeout=0.06):
        return None

    def draw(self, frame, cursor=None):
        self.frames.append((list(frame), cursor))


def _app():
    client = FakeClient()
    app = L.App(client=client, term=FakeTerm())
    app.refresh_status = lambda: None
    return app, client


def _drain(app, timeout=5.0):
    """把后台 worker 投回的事件消费干净（否则线程会拖住断言时序）。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.pump()
        if app.events.empty() and not app.running:
            return
        time.sleep(0.01)


def _assistant_texts(app):
    return [m.text for m in app.st.msgs if m.kind == "assistant"]


# ══════════════════════════════════════════════════════════════════
# A. 流式中切会话：运行态清空，B 发消息不再 steer 进 A
# ══════════════════════════════════════════════════════════════════
def t_a_switch_clears_runtime():
    print("\n[A] 流式中切会话清运行态 / 不 steer")
    app, client = _app()
    app.st.session = "A"
    app.running = True
    app.turn_id = "t-A"
    app.st.streaming = True
    app.st.turn_phase = "streaming"
    app.st.tool_name = "read_file"
    app._interrupted = True

    ok = app._switch_session("B")
    check("切会话成功", ok is True)
    check("running 清零", app.running is False, app.running)
    check("turn_id 清零", app.turn_id == "", app.turn_id)
    check("streaming 清零", app.st.streaming is False)
    check("流式阶段清零", app.st.turn_phase == "" and app.st.phase == "",
          (app.st.turn_phase, app.st.phase))
    check("工具态清零", app.st.tool_name == "" and app.st.tool_t0 == 0.0)
    check("中断标记清零", app._interrupted is False)
    check("会话名切到 B", app.st.session == "B", app.st.session)

    # B 里发消息：running 已清 → 不会走 steer 分支
    app._start_turn("B 的新消息")
    check("B 发消息不调用 steer", client.steers == [], client.steers)
    check("B 的消息进了 chats", len(client.chats) == 1, client.chats)
    _drain(app)


# ══════════════════════════════════════════════════════════════════
# B. 旧会话迟到的 _done 不复位新会话 running
# ══════════════════════════════════════════════════════════════════
def t_b_late_done_keeps_running():
    print("\n[B] 旧会话迟到 _done 不复位 B 的 running")
    app, _client = _app()
    app.st.session = "A"
    app.running = True
    app.turn_id = "t-A"
    app._switch_session("B")
    # [2026-11-07 · 第二步] 归属不再是「预留配额」，而是切换时推进的发起序号：
    # 旧 worker 的 `_done` 带的是旧序号，与当前序号对不上即丢弃。
    stale_seq = int(getattr(app, "_turn_seq", 0) or 0) - 1
    check("切换会话推进了发起序号", int(app._turn_seq) == 1, app._turn_seq)

    app.running = True
    app.turn_id = "t-B"
    app.st.streaming = True
    app.apply_event("_done", {"turn_id": "t-A", "_seq": stale_seq})
    check("旧 _done 被丢弃后 B 仍在跑", app.running is True, app.running)
    check("B 的 turn_id 未被改", app.turn_id == "t-B", app.turn_id)

    # 当前会话自己的 _done（序号是本回合）照常收尾
    app.apply_event("_done", {"turn_id": "t-B",
                              "_seq": int(app._turn_seq)})
    check("当前会话 _done 正常收尾", app.running is False, app.running)


def t_b_end_and_done_close_once():
    print("\n[B2] 终局 end 与线程 _done 只收尾一次（取代 _end_permits 计数）")
    app, _client = _app()
    app.st.session = "B"
    app._turn_seq = 1
    app.turn_id = "t-B"
    app._turn_owner = {"t-B": 1}
    app.running = True
    app.st.streaming = True

    app.apply_event("end", {"turn_id": "t-B"})
    check("终局 end 收尾", app.running is False, app.running)

    # 同一回合的 `_done` 紧随其后：只销账，不再复位、不再放行排队消息。
    app.running = True
    app.apply_event("_done", {"turn_id": "t-B", "_seq": 1})
    check("同一回合的 _done 只销账", app.running is True, app.running)


def t_b_interrupt_then_new_turn():
    print("\n[B3] P1-01：中断后立刻起新回合，旧 end/_done 都不得命中")
    app, _client = _app()
    app.st.session = "A"
    # 回合 1：发起序号 1，turn_id 已拿到
    app._turn_seq = 1
    app.turn_id = "t-1"
    app._turn_owner = {"t-1": 1}
    app.running = True
    app.st.streaming = True
    # 用户按 Esc 后立刻发新消息：新回合序号 2，但 chat 还没返回，
    # `self.turn_id` 仍停在 t-1 —— 这正是误判的前提。
    app._turn_seq = 2
    app.running = True
    app.st.streaming = True

    app.apply_event("end", {"turn_id": "t-1"})
    check("旧终局 end 不收尾新回合", app.running is True, app.running)
    app.apply_event("_done", {"turn_id": "t-1", "_seq": 1})
    check("旧 _done 不收尾新回合", app.running is True, app.running)

    # 新回合自己的终局照常收尾
    app.turn_id = "t-2"
    app._note_turn_owner("t-2", 2)
    app.apply_event("end", {"turn_id": "t-2"})
    check("新回合终局 end 正常收尾", app.running is False, app.running)


# ══════════════════════════════════════════════════════════════════
# C. 旧会话分片不进入 B 的消息列表
# ══════════════════════════════════════════════════════════════════
def t_c_old_fragments_dropped():
    print("\n[C] 旧会话分片不落新视图")
    app, _client = _app()
    app.st.session = "B"
    app._sess_epoch = 3
    app.st.msgs = [V.Msg("assistant", "B 的历史回复")]
    app._turn_asst = None

    # 旧代次的分片：丢弃，且不许粘到历史 assistant 上
    app.apply_event("content", tag_stream_event({"text": "旧分片"}, "A", 2))
    check("旧分片未落消息列表", _assistant_texts(app) == ["B 的历史回复"],
          _assistant_texts(app))
    check("历史 assistant 未被续写", app.st.msgs[-1].text == "B 的历史回复",
          app.st.msgs[-1].text)

    # 同会话名但旧代次（切走再切回 A 的情形）也不能落
    app.apply_event("content", tag_stream_event({"text": "旧代次"}, "B", 1))
    check("同名旧代次分片被丢弃", _assistant_texts(app) == ["B 的历史回复"],
          _assistant_texts(app))

    # 当前代次的分片正常渲染，且另起一条（不续写历史）
    app.apply_event("content", tag_stream_event({"text": "新回复"}, "B", 3))
    check("当前分片另起一条 assistant",
          _assistant_texts(app) == ["B 的历史回复", "新回复"],
          _assistant_texts(app))


def t_c_legacy_event_renders():
    print("\n[C2] 缺归属字段的旧格式事件按当前会话渲染（向后兼容）")
    app, _client = _app()
    app.st.session = "B"
    app.apply_event("content", {"text": "旧服务端分片"})
    check("无 session 字段仍渲染",
          _assistant_texts(app) == ["旧服务端分片"], _assistant_texts(app))
    app.apply_event("content", {"text": "续写"})
    check("无字段事件仍可合并", _assistant_texts(app) == ["旧服务端分片续写"],
          _assistant_texts(app))


# ══════════════════════════════════════════════════════════════════
# D. 重连重放：旧会话事件识别并丢弃
# ══════════════════════════════════════════════════════════════════
def t_d_replay_ownership():
    print("\n[D] 重连重放的归属判定")
    app, _client = _app()
    app.st.session = "B"
    app._sess_epoch = 5
    app.turn_id = "t-B"
    app.st.msgs = [V.Msg("assistant", "B 现有回复")]

    # 旧会话重连成功：不能把 turn_id 改回旧回合
    handled = app._pump_special(
        "_resubscribed", tag_stream_event({"turn_id": "t-A"}, "A", 4))
    check("旧 _resubscribed 被消费", handled is True)
    check("turn_id 未被改回旧回合", app.turn_id == "t-B", app.turn_id)
    check("旧重连不置 streaming", app.st.streaming is False)

    # 旧会话历史回填：不能灌进当前视图
    handled = app._pump_special(
        "_history_restore",
        tag_stream_event({"history": {"msgs": [{"role": "assistant",
                                               "text": "A 的历史"}]}}, "A", 4))
    check("旧 _history_restore 被消费", handled is True)
    check("当前视图未被旧历史覆盖",
          _assistant_texts(app) == ["B 现有回复"], _assistant_texts(app))

    # 当前会话的重放照常生效
    handled = app._pump_special(
        "_resubscribed", tag_stream_event({"turn_id": "t-B2"}, "B", 5))
    check("当前 _resubscribed 生效", handled is True and app.turn_id == "t-B2",
          app.turn_id)


# ══════════════════════════════════════════════════════════════════
# E. 流归属标记：登记过的旧回合 / chat 未返回就切走
# ══════════════════════════════════════════════════════════════════
def t_e_stream_tag():
    print("\n[E] 流归属标记")
    app, _client = _app()
    app.st.session = "A"
    app._sess_epoch = 7

    sess, epoch = app._stream_tag("t-A", ticket=("A", 7))
    check("正常流带当前会话与代次", (sess, epoch) == ("A", 7), (sess, epoch))

    app._stale_turns = {"t-old"}
    sess, epoch = app._stream_tag("t-old", ticket=("A", 7))
    check("已登记的旧回合标记为不匹配", (sess, epoch) == ("", -1), (sess, epoch))
    check("旧回合登记被消耗", app._stale_turns == set(), app._stale_turns)

    # [2026-11-07 · 第二步] 「chat 没返回就切走」不再靠数量配额：发起时的
    # 代次快照（ticket）与当前代次不一致就是旧流。
    sess, epoch = app._stream_tag("t-late", ticket=("A", 6))
    check("chat 未返回就切走：迟到流被标记",
          (sess, epoch) == ("", -1), (sess, epoch))
    # 同一个当前代次发起的流，不会被任何「旧账」领走（改前这里会被配额吞掉，
    # 表现为新会话整轮不渲染、旧流反而渲染进新会话）。
    sess, epoch = app._stream_tag("t-new", ticket=("B", 7))
    check("新会话刚起的流不被旧账领走",
          (sess, epoch) == ("A", 7), (sess, epoch))


# ══════════════════════════════════════════════════════════════════
# F. P2-14：接续必须是「发起时那个会话」，对不上就拒绝并告知
# ══════════════════════════════════════════════════════════════════
class _SessClient:
    """只实现 session.resubscribe 用到的四个方法，不碰真实 HTTP。"""

    def __init__(self, turns=None, pending=None, session="B"):
        self.turns = list(turns or [])
        self.pending = pending or {"pending": False}
        self.session = session
        self.resumed = []

    def status(self, retries=None):
        return {"session": self.session}

    def active_turns(self, wait_seconds=5):
        return {"turns": list(self.turns)}

    def pending_turn(self):
        return self.pending

    def resume_turn(self, tid):
        self.resumed.append(tid)
        return {"turn_id": tid, "session": self.session}


def _patch(fn):
    """临时替换 cli/session.resubscribe，返回还原函数。"""
    from xlly_harness.cli import session as SESS
    orig = SESS.resubscribe
    SESS.resubscribe = fn
    return lambda: setattr(SESS, "resubscribe", orig)


def _events_now(app):
    """把事件队列里当前已有的条目取空（不驱动 pump）。"""
    out = []
    while True:
        try:
            out.append(app.events.get_nowait())
        except Exception:                                # noqa: BLE001
            return out


def t_f_session_expected_no_fallback():
    print("\n[F1] session.resubscribe：给了发起会话就不再退回别的会话")
    from xlly_harness.cli import session as SESS
    logs = []
    orig_re = SESS.reconnect
    SESS.reconnect = lambda *a, **k: True
    try:
        c = _SessClient(turns=[{"id": "t-A", "session": "A"}])
        # 改前行为（不传 expected_session）：当前会话 B 没回合 -> 退回 A 的
        legacy = SESS.resubscribe(c, "", log=logs.append)
        check("旧调用方仍可退回第一个活跃回合（兼容）",
              legacy.get("turn_id") == "t-A" and legacy.get("session") == "A",
              legacy)
        logs[:] = []
        strict = SESS.resubscribe(c, "", log=logs.append,
                                  expected_session="B")
        check("发起会话 B 没有回合时返回空，不接 A 的",
              strict.get("turn_id") == "", strict)
        check("拒绝原因写明是别的会话",
              any("已拒绝接续其他会话" in m for m in logs), logs)
        ok = SESS.resubscribe(c, "", log=logs.append, expected_session="A")
        check("发起会话 A 自己的回合可接续", ok.get("turn_id") == "t-A", ok)

        # 待接续残留属于别的会话：连 resume_turn 都不该调用
        c2 = _SessClient(turns=[], pending={
            "pending": True, "turn": {"turn_id": "t-P", "session": "A"}})
        r2 = SESS.resubscribe(c2, "", expected_session="B")
        check("别的会话的待接续回合被拒绝",
              r2.get("turn_id") == "" and c2.resumed == [], (r2, c2.resumed))
    finally:
        SESS.reconnect = orig_re


def t_f_resub_rejects_foreign_session():
    print("\n[F2] _resubscribe_turn：接续结果会话对不上就拒绝并告知")
    app, _client = _app()
    app.st.session = "B"
    app._sess_epoch = 2
    app.turn_id = "t-B"
    calls = []

    def fake(client, old_turn_id="", log=None, expected_session=""):
        calls.append(expected_session)
        return {"turn_id": "t-A", "how": "active", "session": "A"}

    restore = _patch(fake)
    try:
        tid = app._resubscribe_turn("t-B", tag=("B", 2))
    finally:
        restore()
    evs = _events_now(app)
    check("外来会话的回合被拒绝", tid == "", tid)
    check("没有 _resubscribed 事件",
          not any(e == "_resubscribed" for e, _ in evs), evs)
    check("没有历史回填事件",
          not any(e == "_history_restore" for e, _ in evs), evs)
    check("turn_id 未被改成别人的", app.turn_id == "t-B", app.turn_id)
    check("发起会话 B 被传给接续实现", calls == ["B"], calls)
    check("拒绝原因同时点名两个会话",
          "A" in app._resub_reject and "B" in app._resub_reject,
          app._resub_reject)

    # 端到端：流断 -> 试图接续 -> 拒绝原因进入 _resub_failed，用户看得见
    app2, client2 = _app()
    app2.st.session = "B"
    app2._sess_epoch = 2

    def _boom(tid, timeout=1800):
        raise ConnectionError("connection refused")

    client2.stream = _boom
    restore = _patch(fake)
    try:
        app2._stream_loop("t-B", ("B", 2))
    finally:
        restore()
    failed = [d for e, d in _events_now(app2) if e == "_resub_failed"]
    check("用户收到明确的拒绝告知",
          bool(failed) and "拒绝接续" in str(failed[-1].get("text")), failed)


def t_f_resub_uses_initiating_session():
    print("\n[F3] 校验用的是发起时会话，不是当前会话")
    app, _client = _app()
    app.st.session = "B"
    app._sess_epoch = 2
    app.turn_id = "t-B"
    calls = []

    def fake(client, old_turn_id="", log=None, expected_session=""):
        calls.append(expected_session)
        return {"turn_id": "t-A2", "how": "resumed", "session": "A"}

    restore = _patch(fake)
    try:
        tid = app._resubscribe_turn("t-A", tag=("A", 1))
    finally:
        restore()
    evs = _events_now(app)
    check("按发起会话 A 校验（不是当前 B）", calls == ["A"], calls)
    check("同会话接续成功", tid == "t-A2", tid)
    check("_resubscribed 带发起会话标记",
          any(e == "_resubscribed"
              and d.get("_xlly_session") == "A" for e, d in evs), evs)


def t_f_resub_unknown_session_compat():
    print("\n[F4] 旧服务端不返回 session 字段：仍按发起会话接续")
    app, _client = _app()
    app.st.session = "B"
    app._sess_epoch = 2

    def fake(client, old_turn_id="", log=None, expected_session=""):
        return {"turn_id": "t-B2", "how": "active", "session": ""}

    restore = _patch(fake)
    try:
        tid = app._resubscribe_turn("t-B", tag=("B", 2))
    finally:
        restore()
    check("字段缺失时向后兼容接续", tid == "t-B2", tid)
    check("字段缺失不写拒绝原因", app._resub_reject == "", app._resub_reject)


def t_f_resub_stale_stream_refused():
    print("\n[F5] 已切走会话的旧流不发起接续")
    app, _client = _app()
    app.st.session = "B"
    app._sess_epoch = 2
    calls = []

    def fake(client, old_turn_id="", log=None, expected_session=""):
        calls.append(expected_session)
        return {"turn_id": "t-A", "how": "active", "session": "A"}

    restore = _patch(fake)
    try:
        tid = app._resubscribe_turn("t-old", tag=("", -1))
    finally:
        restore()
    check("旧流不调用接续实现", calls == [], calls)
    check("旧流返回空", tid == "", tid)
    check("拒绝原因说明会话已切走", "切走" in app._resub_reject,
          app._resub_reject)


# ══════════════════════════════════════════════════════════════════
# G. P2-15：计划面板与提问面板互斥，Enter 不再误批准计划
# ══════════════════════════════════════════════════════════════════
def t_g_ask_parks_plan():
    print("\n[G1] 提问到达时计划面板让位，Enter 交给提问")
    app, _client = _app()
    app.st.plan_pending = {"goal": "g", "plan": "1. 做点什么",
                           "steps": 1, "sel": 0}
    # 改前：两个面板共存，_key_panels 先命中计划分支 -> 误批准整份计划
    app._ev_ask("ask_user", {"question": "允许执行吗？",
                             "options": [{"label": "允许"}]})
    check("提问打开后计划面板已收起", app.st.plan_pending is None,
          app.st.plan_pending)
    check("提问面板存在", app.st.ask is not None, app.st.ask)

    calls = {"plan": [], "ask": []}
    app._plan_action = lambda approve: calls["plan"].append(approve)
    app._answer_ask = lambda text: calls["ask"].append(text)
    app.st.composer = ""
    app._key_panels("enter")
    check("空输入框回车没有批准计划", calls["plan"] == [], calls)
    check("回车交给提问面板", calls["ask"] == ["允许"], calls)


def t_g_poll_plan_respects_ask():
    print("\n[G2] 提问期间轮询不再弹计划；提问结束后计划恢复")
    app, client = _app()
    app.st.connected = True

    def _plan_pending(timeout=6):
        return {"pending": True, "phase": "awaiting_approval",
                "plan": "1. 做点什么", "goal": "g", "steps": 1}

    client.plan_pending = _plan_pending
    app.st.ask = {"question": "允许执行吗？", "options": [], "sel": 0,
                  "allow_input": True}
    app.st.plan_pending = {"goal": "g", "plan": "1. 做点什么",
                           "steps": 1, "sel": 0}
    app._poll_plan()
    check("提问期间不弹计划面板", app.st.plan_pending is None,
          app.st.plan_pending)

    app.st.ask = None
    app._poll_plan()
    check("提问结束后计划面板恢复", bool(app.st.plan_pending),
          app.st.plan_pending)


# ══════════════════════════════════════════════════════════════════
# H. P2-06/P2-07：起下一回合只有一个许可，插话回声不重复
# ══════════════════════════════════════════════════════════════════
def t_h_single_finish_permit():
    print("\n[H1] end 收尾后，迟到的 _done 不再放行第二个回合")
    app, _client = _app()
    app.running = True
    app.turn_id = "t-A"
    app.pending = ["排队一句"]
    app.st.queued = 1
    started = []
    app.submit = lambda text: started.append(text)

    app._ev_final("end", {"turn_id": "t-A", "status": "ok"})
    check("权威 end 放行一次排队消息", started == ["排队一句"], started)

    # 模拟 _start_turn 已起回合 B
    app.running = True
    app.turn_id = "t-B"
    # 真实 `_worker` 入队的 `_done` 一定带 turn_id 与 `_seq`：这里用回合 A 的。
    app._ev_final("_done", {"turn_id": "t-A", "_seq": 1})
    check("迟到的 _done 不再放行第二次", started == ["排队一句"], started)
    check("迟到的 _done 不复位新回合 running", app.running is True,
          app.running)


def t_h_only_turn_end_finalizes():
    print("\n[H2] 只有带 turn_id 的 end 算终局；_done 负责兜底")
    app, _client = _app()
    app.running = True
    app.turn_id = "t-C"
    app.pending = ["排队二"]
    app.st.queued = 1
    started = []
    app.submit = lambda text: started.append(text)

    # agent 层 end（无 turn_id）：不是本回合终局
    app._ev_final("end", {"status": "ok"})
    check("agent 层 end 不放行、不停回合",
          started == [] and app.running is True, (started, app.running))

    # 别的 turn 的终局：同样不许复位本回合
    app._ev_final("end", {"turn_id": "t-OTHER"})
    check("别的 turn 的 end 不复位本回合",
          started == [] and app.running is True, (started, app.running))

    # 没有权威 end 时，worker 的 _done 仍是兜底收尾
    app._ev_final("_done", {})
    check("_done 兜底放行排队消息", started == ["排队二"], started)
    check("_done 兜底复位 running", app.running is False, app.running)


def t_h_steer_echo_dedup():
    print("\n[H3] 插话成功：服务端 steer 回声不重复落一条")
    app, _client = _app()
    app.st.msgs.append(V.Msg("user", "补充一句"))
    n = len(app.st.msgs)
    app._ev_hint("steer", {"text": "补充一句"})
    check("本地已回显的插话不再重复", len(app.st.msgs) == n, app.st.msgs)
    app._ev_hint("steer", {"text": "另一句"})
    check("非本地回声的 steer 仍可见", len(app.st.msgs) == n + 1,
          app.st.msgs)


def t_h_steer_failure_single_bubble():
    print("\n[H4] 插话失败转排队：只回显一次（改前两个气泡、history 写两遍）")
    app, client = _app()
    app.st.session = "A"
    app.running = True
    app.turn_id = "t-1"

    def _boom(*_a, **_k):
        raise RuntimeError("网络断了")

    client.steer = _boom

    app._start_turn("排队这句话")
    users = [m for m in app.st.msgs if getattr(m, "kind", "") == "user"]
    check("插话失败时先不制造气泡", users == [], [m.text for m in users])
    check("消息进入队列", app.pending == ["排队这句话"], app.pending)
    check("history 未提前写入", app.history == [], app.history)

    # 回合结束 → 排队回放：回显与 history 只发生在这一次
    app.running = False
    app._drain_pending()
    _drain(app)
    users = [m for m in app.st.msgs if getattr(m, "kind", "") == "user"]
    check("回放后只有一个气泡", len(users) == 1, [m.text for m in users])
    check("history 只写一次", app.history == ["排队这句话"], app.history)


def main():
    t_a_switch_clears_runtime()
    t_b_late_done_keeps_running()
    t_b_end_and_done_close_once()
    t_b_interrupt_then_new_turn()
    t_c_old_fragments_dropped()
    t_c_legacy_event_renders()
    t_d_replay_ownership()
    t_e_stream_tag()
    t_f_session_expected_no_fallback()
    t_f_resub_rejects_foreign_session()
    t_f_resub_uses_initiating_session()
    t_f_resub_unknown_session_compat()
    t_f_resub_stale_stream_refused()
    t_g_ask_parks_plan()
    t_g_poll_plan_respects_ask()
    t_h_single_finish_permit()
    t_h_only_turn_end_finalizes()
    t_h_steer_echo_dedup()
    t_h_steer_failure_single_bubble()
    print("\n==== %d 项失败 ====" % len(FAILS))
    for name in FAILS:
        print("  - " + name)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
