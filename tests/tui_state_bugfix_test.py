# -*- coding: utf-8 -*-
"""TUI 状态机/设置/会话修复回归（2026-11-08 C-01/C-02/C-03/C-04）。

对应只读审计 `2026-11-08/tui-bugscan/audit/state.md` 的四条实测缺陷：

  C-01（会丢数据）切工作区没接会话隔离：旧工作区回合的 content 续写进新工作区
       视图、`_reload_history()` 按**旧**会话名拉历史、新工作区发的第一句话
       被 `steer` 进旧回合。
  C-02（会误导）设置页允许 scroll_speed 1–50，`_refresh_status_cfg` 回读却钳
       1–20，用户设 50 后每 5 秒轮询被静默改回 20。
  C-03（口径）leader_timeout 设置页 0.1–30、回读只认 0.5–10，合法值被丢弃。
  C-04（显示）选「撤回并回滚最近一轮文件」成功后仍提示「文件未回滚」。

运行：python tests/tui_state_bugfix_test.py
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
    """只实现本组断言会碰到的客户端方法；不发真实 HTTP。"""

    def __init__(self):
        self.history_calls = []
        self.steers = []
        self.chats = []
        self.undo_calls = 0
        self.requests = []

    # 工作区路径
    def workspace_switch(self, name):
        self.requests.append(("workspace_switch", name))
        return {"ok": True, "workspace": name, "session": "sess-" + name,
                "cwd": ""}

    def history(self, name=None):
        self.history_calls.append(name)
        return {"session": name or "", "messages": []}

    def status(self, retries=None):
        return {}

    def chat(self, text, session=None, images=None, goal_auto=False):
        self.chats.append(text)
        return {"ok": True, "turn_id": "t-new", "session": session or ""}

    def stream(self, turn_id, timeout=600, poll_interval=0.2, on_idle=None):
        return iter(())

    def steer(self, turn_id, text):
        self.steers.append((turn_id, text))
        return {"ok": True}

    # 撤回路径
    def undo_session(self, session=None):
        self.undo_calls += 1
        return {"ok": True, "removed": 3}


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
    # 沙箱里不起真实网络：状态/侧栏投影打桩（本文件断言的是状态迁移，不是渲染）
    app.refresh_status = lambda: None
    app.refresh_sidebar = lambda: None
    return app, client


def _app_with_real_refresh():
    """B/C 组要测真实 `refresh_status` 的配置回读投影（A/D 组用打桩版）。"""
    app, client = _app()
    try:
        del app.refresh_status          # 去掉实例桩，走回 StatusMixin 真实现
    except AttributeError:
        pass
    return app, client


def _drain(app, timeout=5.0):
    """把后台 worker 投回的事件消费干净（否则线程会拖住断言时序）。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        app.pump()
        if app.events.empty() and not app.running:
            return
        time.sleep(0.01)


# ══════════════════════════════════════════════════════════════════
# A. C-01 切工作区必须接会话隔离（四条断言）
# ══════════════════════════════════════════════════════════════════
def t_a_switch_workspace_isolates_turn():
    print("\n[A] C-01 切工作区：清运行态 / 旧内容不落新视图 / 按新会话名拉历史 / 不 steer")
    app, client = _app()
    app.st.session = "main"
    app.st.workspace = "ws1"
    app.st.msgs = [V.Msg("user", "旧工作区的用户消息")]
    # 旧工作区里有一个在跑的回合（会话名 main、代次 7、turn_id t-old）
    app.running = True
    app.turn_id = "t-old"
    app._turn_seq = 1
    app._turn_owner = {"t-old": 1}
    app._sess_epoch = 7
    app.st.streaming = True
    app.st.turn_phase = "streaming"
    app._turn_asst = None

    ok = app._switch_workspace("ws2")
    check("切工作区成功", ok is True)
    # ① 运行态与回合身份全部清空（改前 running/turn_id 都还停在旧回合）
    check("running 清零", app.running is False, app.running)
    check("turn_id 清零", app.turn_id == "", app.turn_id)
    check("旧回合登记清空", app._turn_owner == {}, app._turn_owner)
    check("会话代次推进（旧流据此丢弃）", app._sess_epoch == 8,
          app._sess_epoch)
    check("工作区/会话名已切", app.st.workspace == "ws2"
          and app.st.session == "sess-ws2",
          (app.st.workspace, app.st.session))
    # ② 历史必须按**新**会话名拉（改前在改名前 reload，拉的是 main 的历史）
    check("历史按新会话名拉", client.history_calls == ["sess-ws2"],
          client.history_calls)
    # ③ 旧回合的迟到分片不得写进新工作区对话区
    app.apply_event("content", tag_stream_event({"text": "旧工作区输出"},
                                                "main", 7, "t-old"))
    _txts = [m.text for m in app.st.msgs if m.kind == "assistant"]
    check("旧回合 content 不落新视图", _txts == [], _txts)
    # ④ 新工作区发消息：不得 steer 进旧回合，必须起新回合
    app._stream_turn = lambda *a, **k: None      # 不测流式，只测路由
    app._start_turn("新工作区里的提问")
    check("新消息不被 steer 进旧回合", client.steers == [], client.steers)
    _drain(app)                                  # 等后台 worker 真正发起 chat
    check("新消息进了新回合 chat", client.chats == ["新工作区里的提问"],
          client.chats)


def t_a_no_running_turn_still_ok():
    """没有在跑回合时切工作区：照常成功，不清出一条假错误。"""
    print("\n[A2] 没有在途回合时切工作区仍成功")
    app, client = _app()
    app.st.session = "main"
    app.st.workspace = "ws1"
    app.st.msgs = [V.Msg("user", "旧消息")]
    ok = app._switch_workspace("ws3")
    check("切工作区成功", ok is True)
    check("旧消息已清空", app.st.msgs == [], app.st.msgs)
    check("历史按新会话名拉", client.history_calls == ["sess-ws3"],
          client.history_calls)
    check("running 仍为 False", app.running is False)


# ══════════════════════════════════════════════════════════════════
# B. C-02 滚轮速度：设置页 1..50 与回读 1..50 同口径
# ══════════════════════════════════════════════════════════════════
def t_b_scroll_speed_range_single_source():
    print("\n[B] C-02 scroll_speed 回读不再把 21–50 钳成 20")
    from xlly_harness.cli.tui_setting_pages import RANGES
    from xlly_harness.cli.tui_state import SCROLL_SPEED_MAX, SCROLL_SPEED_MIN
    rng = RANGES.get("ui.scroll_speed") or {}
    check("设置页范围 = 常量", (rng.get("min"), rng.get("max"))
          == (SCROLL_SPEED_MIN, SCROLL_SPEED_MAX),
          (rng.get("min"), rng.get("max"),
           SCROLL_SPEED_MIN, SCROLL_SPEED_MAX))
    app, _client = _app_with_real_refresh()
    app._cfg_get = lambda: {"ui": {"scroll_speed": 50}}
    app.st.scroll_speed = 50                     # 设置页 apply 后内存里的值
    app.refresh_status()                         # 5s 轮询/回合收尾都走这条
    check("设 50 后回读仍 50", app.st.scroll_speed == 50, app.st.scroll_speed)
    app._cfg_get = lambda: {"ui": {"scroll_speed": 20}}
    app.refresh_status()
    check("设 20 后回读仍 20", app.st.scroll_speed == 20, app.st.scroll_speed)
    app._cfg_get = lambda: {"ui": {"scroll_speed": 999}}
    app.refresh_status()
    check("超上限被钳到常量上限", app.st.scroll_speed == SCROLL_SPEED_MAX,
          app.st.scroll_speed)


# ══════════════════════════════════════════════════════════════════
# C. C-03 leader_timeout 回读口径与设置页一致（0.1..30）
# ══════════════════════════════════════════════════════════════════
def t_c_leader_timeout_range_single_source():
    print("\n[C] C-03 leader_timeout 回读不再丢弃 0.1/20/30 合法值")
    from xlly_harness.cli.tui_setting_pages import RANGES
    from xlly_harness.cli.tui_state import (LEADER_TIMEOUT_MAX,
                                            LEADER_TIMEOUT_MIN)
    rng = RANGES.get("ui.leader_timeout") or {}
    check("设置页范围 = 常量", (rng.get("min"), rng.get("max"))
          == (LEADER_TIMEOUT_MIN, LEADER_TIMEOUT_MAX),
          (rng.get("min"), rng.get("max")))
    app, _client = _app_with_real_refresh()
    for want in (0.1, 20.0, 30.0):
        app._cfg_get = lambda v=want: {"ui": {"leader_timeout": v}}
        app.st.leader_timeout = 2.0              # 先回到默认，避免"没改"混淆
        app.refresh_status()
        check("回读 %.1f 生效" % want, app.st.leader_timeout == want,
              app.st.leader_timeout)
    app._cfg_get = lambda: {"ui": {"leader_timeout": 45.0}}
    app.st.leader_timeout = 2.0
    app.refresh_status()
    check("越界值不生效（保留旧值）", app.st.leader_timeout == 2.0,
          app.st.leader_timeout)


# ══════════════════════════════════════════════════════════════════
# D. C-04 撤回文案：files=True 不得再说「文件未回滚」
# ══════════════════════════════════════════════════════════════════
def _patch_snapshot():
    """临时替换 turn_snapshot 的两个入口，返回还原函数。"""
    from xlly_harness.agent import turn_snapshot as TS
    orig = (TS.last_snapshot, TS.restore_turn)
    TS.last_snapshot = lambda: {"turn": "main-1"}
    TS.restore_turn = lambda turn, dry_run=False: {
        "restored": 2, "deleted": 1, "errors": [], "missing": []}
    return lambda: (setattr(TS, "last_snapshot", orig[0]),
                    setattr(TS, "restore_turn", orig[1]))


def t_d_undo_files_message():
    print("\n[D] C-04 撤回文案与是否回滚文件一致")
    app, client = _app()
    app.st.session = "main"
    notices = []
    app._notice = lambda text, follow=None: notices.append(text)
    restore = _patch_snapshot()
    try:
        app._do_undo(files=True)
    finally:
        restore()
    check("files=True 确实调用了撤回", client.undo_calls == 1, client.undo_calls)
    check("files=True 不再说「文件未回滚」",
          not any("文件未回滚" in n for n in notices), notices)
    check("files=True 有回滚结果提示",
          any("文件回滚" in n for n in notices), notices)

    app2, client2 = _app()
    app2.st.session = "main"
    notices2 = []
    app2._notice = lambda text, follow=None: notices2.append(text)
    app2._do_undo(files=False)
    check("files=False 仍保留「文件未回滚」",
          any("文件未回滚" in n for n in notices2), notices2)


def main():
    t_a_switch_workspace_isolates_turn()
    t_a_no_running_turn_still_ok()
    t_b_scroll_speed_range_single_source()
    t_c_leader_timeout_range_single_source()
    t_d_undo_files_message()
    print("\n==== %d 项失败 ====" % len(FAILS))
    for name in FAILS:
        print("  - " + name)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
