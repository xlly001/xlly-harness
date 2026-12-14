# -*- coding: utf-8 -*-
"""TUI 会话级调用显式带 session 名（2026-11-08 task-7）。

背景：state 审计 §4 第 3 条（与 P2-15 同类）。`/rewind`、goal 模式的 history 基线、
`/undo` `/redo` `/compact` 原来都不带会话名 → 客户端/服务端回落到**全局 current**。
多客户端共用一个后端时，这些“会话级”动作会作用到别人正在看的会话上。

修法：各调用点显式 `session=self.st.session`（空串传 None，让客户端按自己的
session/服务端 current 兜底，绝不传空串把服务端带偏）。

本测试用假 client 记录**真实传参**，不联网。

运行：python tests/tui_session_scope_bugfix_test.py
"""
import inspect
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.cli import tui_loop as L  # noqa: E402
from xlly_harness.client.api import XllyClient  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("  [ok] " + name)
        return True
    FAILS.append(name)
    print("  [FAIL] %s %r" % (name, detail))
    return False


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


class ScopeClient:
    """记录每个会话级调用的真实参数（含默认值 None）。"""

    def __init__(self):
        self.calls = []

    def _rec(self, name, *args, **kwargs):
        self.calls.append((name, args, dict(kwargs)))

    def last(self, name):
        for c in reversed(self.calls):
            if c[0] == name:
                return c
        return None

    # ── 会话级调用（签名与 XllyClient 一致）──
    def history(self, name=None):
        self._rec("history", name)
        return {"session": name or "", "messages": [
            {"role": "user", "content": "早先的问句", "ts": 1.0},
            {"role": "assistant", "content": "早先的回答", "ts": 2.0}]}

    def rewind_session(self, before_user, session=None):
        self._rec("rewind_session", before_user, session)
        return {"ok": True, "removed": 2, "kept": 1,
                "before_user": int(before_user), "files_reverted": False}

    def undo_session(self, session=None):
        self._rec("undo_session", session)
        return {"ok": True, "removed": 2, "files_reverted": False}

    def redo_session(self, session=None):
        self._rec("redo_session", session)
        return {"ok": True, "restored": 2, "files_reverted": False}

    def compact_session(self, session=None):
        self._rec("compact_session", session)
        return {"ok": True, "before": 5, "after": 2}

    def mode_start(self, kind, text):
        self._rec("mode_start", kind, text)
        return {"ok": True, "jid": "j1"}

    def status(self, retries=None):
        return {}


def _app(session="sessA"):
    client = ScopeClient()
    app = L.App(client=client, term=FakeTerm())
    app.st.session = session
    app.st.connected = True
    app.refresh_status = lambda: None          # 不测状态投影
    app._notice = lambda text, follow=None: None
    return app, client


def _args(call):
    return call[1] if call else None


def _kw(call):
    return call[2] if call else None


# ══════════════════════════════════════════════════════════════════
# A. /rewind：读历史 + 回退都点名会话
# ══════════════════════════════════════════════════════════════════
def t_a_rewind_scope():
    print("\n[A] /rewind 显式带会话名")
    app, client = _app()
    app._open_rewind()
    c = client.last("history")
    check("打开回退时间线按 st.session 拉历史", c is not None
          and _args(c) == ("sessA",), _args(c))
    app._do_rewind(2)
    c = client.last("rewind_session")
    check("回退对话传 before_user + session",
          c is not None and _args(c)[0] == 2
          and (_kw(c).get("session") or _args(c)[1]) == "sessA",
          (c,))
    check("回退后按 st.session 重载历史",
          client.last("history") is not None
          and _args(client.last("history"))[0] == "sessA",
          _args(client.last("history")))


# ══════════════════════════════════════════════════════════════════
# B. goal 模式：基线 history 与增量回填都点名会话
# ══════════════════════════════════════════════════════════════════
def t_b_goal_history_scope():
    print("\n[B] goal 模式 history 显式带会话名")
    app, client = _app()
    app._mode_start("goal", "把测试跑绿")
    c = client.last("history")
    check("_mode_start 基线 history 带 session",
          c is not None and _args(c) == ("sessA",), _args(c))
    before = len(client.calls)
    app._goal_hist_ready = False
    app._goal_history_sync()
    c = client.last("history")
    check("_goal_history_sync 回填 history 带 session",
          c is not None and len(client.calls) > before
          and _args(c) == ("sessA",), _args(c))


# ══════════════════════════════════════════════════════════════════
# C. /compact /undo /redo 都点名会话
# ══════════════════════════════════════════════════════════════════
def t_c_session_ops_scope():
    print("\n[C] /compact · /undo · /redo 显式带会话名")
    app, client = _app()
    app._do_compact()
    c = client.last("compact_session")
    check("compact 传 session", c is not None
          and (_kw(c).get("session") or _args(c)[0]) == "sessA", (c,))
    app._do_undo(files=False)
    c = client.last("undo_session")
    check("undo 传 session", c is not None
          and (_kw(c).get("session") or _args(c)[0]) == "sessA", (c,))
    app._do_redo()
    c = client.last("redo_session")
    check("redo 传 session", c is not None
          and (_kw(c).get("session") or _args(c)[0]) == "sessA", (c,))


# ══════════════════════════════════════════════════════════════════
# D. st.session 为空：传 None，不传空串把服务端带偏
# ══════════════════════════════════════════════════════════════════
def t_d_empty_session_not_sent():
    print("\n[D] st.session 为空时传 None（不传空串）")
    app, client = _app(session="")
    app._open_rewind()
    c = client.last("history")
    check("空会话名时 history 传 None", c is not None
          and _args(c) == (None,), _args(c))
    app._do_rewind(1)
    c = client.last("rewind_session")
    check("空会话名时 rewind 传 session=None",
          c is not None and (_kw(c).get("session")
                             if "session" in _kw(c) else _args(c)[1]) is None,
          (c,))
    app._do_compact()
    c = client.last("compact_session")
    check("空会话名时 compact 传 session=None",
          c is not None and (_kw(c).get("session")
                             if "session" in _kw(c) else _args(c)[0]) is None,
          (c,))
    app._do_undo(files=False)
    c = client.last("undo_session")
    check("空会话名时 undo 传 session=None",
          c is not None and (_kw(c).get("session")
                             if "session" in _kw(c) else _args(c)[0]) is None,
          (c,))
    app._do_redo()
    c = client.last("redo_session")
    check("空会话名时 redo 传 session=None",
          c is not None and (_kw(c).get("session")
                             if "session" in _kw(c) else _args(c)[0]) is None,
          (c,))


# ══════════════════════════════════════════════════════════════════
# E. 契约：客户端方法确实接受 session 参数（否则传入会 TypeError）
# ══════════════════════════════════════════════════════════════════
def t_e_client_signatures():
    print("\n[E] XllyClient 会话级方法确实接受会话名")
    check("history(name=None)", "name" in inspect.signature(
        XllyClient.history).parameters)
    for name, pname in (("compact_session", "session"),
                        ("undo_session", "session"),
                        ("redo_session", "session")):
        check("%s(%s=None)" % (name, pname),
              pname in inspect.signature(
                  getattr(XllyClient, name)).parameters)
    params = inspect.signature(XllyClient.rewind_session).parameters
    check("rewind_session(before_user, session=None)",
          "before_user" in params and "session" in params)
    # 服务端路由确实读 payload.session（不是收下就丢）
    from xlly_harness.server import routes_sessions as RS
    for fn in (RS.compact, RS.undo, RS.redo, RS.rewind):
        src = inspect.getsource(fn)
        check("%s 读 payload.session" % fn.__name__,
              'payload.get("session")' in src)


def main():
    t_a_rewind_scope()
    t_b_goal_history_scope()
    t_c_session_ops_scope()
    t_d_empty_session_not_sent()
    t_e_client_signatures()
    print("\n==== %d 项失败 ====" % len(FAILS))
    for name in FAILS:
        print("  - " + name)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
