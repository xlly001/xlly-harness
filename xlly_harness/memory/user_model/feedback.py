"""反馈循环：监听每轮对话。"""
from . import profile, context, infer, store
import sys
from ...quiet import note as _qnote

_state = {"last_user": "", "last_assistant": "", "session": "default", "tools_this_turn": []}

def _extract_assistant_text(msg):
    if not isinstance(msg, dict):
        return ""
    c = msg.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
    return ""

def on_tool(name):
    try:
        _state["tools_this_turn"].append(name)
    except Exception:
        _qnote(sys.exc_info()[1], "memory/user_model/feedback:19")
        pass

def on_user_message(text, session="default"):
    _state["session"] = session or "default"
    _state["tools_this_turn"] = []
    if not text:
        return
    if _state.get("last_assistant"):
        try:
            infer.learn_from_followup(_state["last_assistant"], text, session)
        except Exception:
            _qnote(sys.exc_info()[1], "memory/user_model/feedback:30")
            pass
    try:
        infer.learn_from_user(text, session)
    except Exception:
        _qnote(sys.exc_info()[1], "memory/user_model/feedback:34")
        pass
    try:
        profile.scan(text, session)
    except Exception:
        _qnote(sys.exc_info()[1], "memory/user_model/feedback:38")
        pass
    try:
        context.snapshot(session, text, tools=[])
    except Exception:
        _qnote(sys.exc_info()[1], "memory/user_model/feedback:42")
        pass
    _state["last_user"] = text

def on_assistant_message(msg, session="default"):
    _state["last_assistant"] = _extract_assistant_text(msg)
    _state["session"] = session or _state.get("session", "default")
    try:
        if _state["tools_this_turn"]:
            context.snapshot(_state["session"], _state.get("last_user", ""),
                             tools=list(set(_state["tools_this_turn"])))
    except Exception:
        _qnote(sys.exc_info()[1], "memory/user_model/feedback:53")
        pass

def reset_turn():
    _state["tools_this_turn"] = []

def debug():
    return dict(_state)
