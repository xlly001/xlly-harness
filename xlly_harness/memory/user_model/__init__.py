"""user_model：让 agent 更懂用户。"""
from . import store, profile, context, infer, inject, feedback
import sys
from ...quiet import note as _qnote

def learn_user(text, session="default"):
    feedback.on_user_message(text, session)

def learn_assistant(msg, session="default"):
    feedback.on_assistant_message(msg, session)

def build_context(session="default", **kw):
    return inject.build(session=session, **kw)

def inject_into(history, text):
    return inject.inject_into(history, text)


def note_tool(name):
    """记下本轮调用过的工具。

    [2026-10-04 修] feedback.on_tool 此前**零调用者**（全仓 grep 实证），
    于是 _state["tools_this_turn"] 恒为空 —— inject 里的「近期工具」一行
    永远渲染不出来，context_snap.recent_tools 也永远存成 '[]'
    （实测库里 3 行全是 '[]'）。这里把它暴露出来供主循环调用。
    """
    feedback.on_tool(name)
    return True

def stats():
    return store.stats()

def profile_view(min_conf=0.3):
    return profile.summary(min_conf=min_conf)

def pref_view(domain=None):
    return store.pref_list(domain=domain)

def corrections(limit=20):
    return store.corr_list(limit=limit)

def context_view(session="default", limit=3):
    return context.recent(session, limit=limit)

def _patch():
    # [2026-10-04 fix] 原为 `from ..agent import loop`。本模块位于
    # xlly_harness.memory.user_model，`..` 解析到 xlly_harness.memory，
    # 于是变成不存在的 xlly_harness.memory.agent -> ImportError。
    # 异常被下面的 auto_patch() 吞掉，表现为「补丁静默失效」：
    # 用户画像既不学习也不注入，且没有任何日志。改成三级 `...agent`，
    # 与文件第 4 行的 `...quiet` 同级。
    from ...agent import loop as _loop
    if getattr(_loop.run_agent, "_um_patched", False):
        return
    orig = _loop.run_agent
    def wrapped(*args, **kwargs):
        user_input = kwargs.get("user_input", "")
        history = kwargs.get("history")
        session = kwargs.get("session") or "default"
        for a in args:
            if isinstance(a, str) and not user_input:
                user_input = a
            if isinstance(a, list) and history is None:
                history = a
        if user_input:
            try:
                learn_user(user_input, session)
            except Exception:
                _qnote(sys.exc_info()[1], "memory/user_model/__init__:48")
                pass
        if isinstance(history, list):
            try:
                # [2026-10-25] 子 Agent（turn_context=False）不注入主回合的
                # 画像/偏好/语境块：那不是它的任务上下文（见 loop.turn_context）。
                from ...agent import loop as _loop
                if _loop.turn_context_enabled():
                    ctx = build_context(session=session)
                    if ctx:
                        inject_into(history, ctx)
            except Exception:
                _qnote(sys.exc_info()[1], "memory/user_model/__init__:55")
                pass
        result = orig(*args, **kwargs)
        try:
            msg = result if isinstance(result, dict) else {"role": "assistant", "content": result or ""}
            learn_assistant(msg, session)
        except Exception:
            _qnote(sys.exc_info()[1], "memory/user_model/__init__:61")
            pass
        return result
    wrapped._um_patched = True
    _loop.run_agent = wrapped

def auto_patch():
    try:
        _patch()
        return True
    except Exception:
        return False

auto_patch()
