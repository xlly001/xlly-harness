# -*- coding: utf-8 -*-
"""OpenAI 兼容接口：把 XLLY agent 暴露成一个「模型」（2026-11-03）。

用途
----
DSH 官方 Web 前端（`dsh --profile web`）可以通过 pi-ai 的自定义
OpenAI-compatible 网关配置，把模型请求指到这里。于是：

    DSH 原版 UI  ⇄  /v1/chat/completions  ⇄  XLLY agent（工具/技能/记忆/沙箱）

UI 100% 是 DSH 官方前端，执行 100% 是 XLLY。这是「照搬前端 + 换后端」里
后端桥的第一段：只桥「一次对话出文本」，工具调用仍在 XLLY 内部完成，
DSH 侧看到的是模型直接给出的答复（没有 DSH 自己的工具卡）。

协议
----
- POST /v1/chat/completions
  body: {model, messages:[{role,content}], stream?:bool, ...}
  · stream=false → 标准 chat.completion JSON；
  · stream=true  → SSE `chat.completion.chunk` 序列 + `data: [DONE]`。
- 只取最后一条 user 消息作为本轮输入；system/assistant 历史按 OpenAI
  消息格式回放给 agent（system 丢弃——XLLY 有自己的系统提示词）。
- 非 OpenAI 字段（tools、response_format 等）忽略：工具由 XLLY 自己调度。
- 默认 **关闭 XLLY 自编排**（orchestrate=False）：DSH 把这里当模型补全用，回答要
  是干净的最终文本，而不是「单机自编排」的过程播报；需要自编排时传
  `xlly_orchestrate: true`（或 DSH 侧自定义元数据）即可开启。
"""
import json
import queue
import threading
import time
import uuid

from ..agent.loop import run_agent
from ..i18n import t as _ti18n

_STREAM_TIMEOUT_S = 60 * 30  # 单轮最长半小时；DSH 侧断开由 _sse_llm 负责收尾


def _now():
    return int(time.time())


def _text_of(content):
    """OpenAI content 可能是 str，也可能是 [{"type":"text","text":...}]。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for part in content:
            if isinstance(part, str):
                out.append(part)
            elif isinstance(part, dict):
                if part.get("type") in (None, "text", "input_text") and part.get("text"):
                    out.append(str(part["text"]))
        return "".join(out)
    return "" if content is None else str(content)


def _history(messages):
    """OpenAI messages → XLLY history；system 丢弃，最后一条 user 单独返回。"""
    hist = []
    user_text = ""
    for m in messages or []:
        role = m.get("role") if isinstance(m, dict) else None
        if role not in ("user", "assistant"):
            continue
        txt = _text_of(m.get("content"))
        if not txt:
            continue
        if role == "user":
            user_text = txt
        hist.append({"role": role, "content": txt})
    return hist, user_text


def _resp_text(history, text):
    """把 OpenAI 历史里最后一条 assistant（若有）去掉，避免和本轮输出重复。"""
    if history and history[-1]["role"] == "assistant":
        history = history[:-1]
    return history, text


def _orchestrate_flag(payload):
    """桥默认走 react（回答干净）；payload 显式 xlly_orchestrate=true 才开自编排。"""
    v = payload.get("xlly_orchestrate")
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return False


def completion(payload):
    """非流式：跑一轮 agent，返回 OpenAI chat.completion。"""
    messages = payload.get("messages") or []
    model = str(payload.get("model") or "xlly-agent")
    hist, user_text = _history(messages)
    hist, _ = _resp_text(hist, "")
    if not user_text.strip():
        return {"error": _ti18n("llm.err.no_user_text")}
    parts = []
    state = {"ok": True, "usage": None}

    def hook(ev, data):
        try:
            if ev == "content":
                parts.append(data.get("text") or "")
            elif ev == "usage":
                state["usage"] = _usage_block(data)
            elif ev == "end":
                state["ok"] = data.get("status", "ok")
        except Exception:
            pass

    text = run_agent(user_text, hist, hook=hook,
                     orchestrate=_orchestrate_flag(payload))
    final = "".join(parts).strip() or (text or "").strip()
    return {
        "id": "chatcmpl-" + uuid.uuid4().hex[:24],
        "object": "chat.completion",
        "created": _now(),
        "model": model,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": final},
            "finish_reason": "stop",
        }],
        "usage": state.get("usage") or {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        "xlly": {"status": state.get("ok"), "agent": "xlly"},
    }


def _chunk(cid, model, delta, finish=None, usage=None):
    obj = {
        "id": cid,
        "object": "chat.completion.chunk",
        "created": _now(),
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    if usage is not None:
        obj["usage"] = usage
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


def _usage_block(u):
    """XLLY 的 usage 事件 → OpenAI usage；认长/短两种键名，全空返回 None。"""
    if not isinstance(u, dict):
        return None

    def pick(*keys):
        for k in keys:
            v = u.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return int(v)
        return 0

    p = pick("prompt_tokens", "prompt", "input_tokens")
    c = pick("completion_tokens", "completion", "output_tokens")
    t = pick("total_tokens", "total") or (p + c)
    if not (p or c or t):
        return None
    return {"prompt_tokens": p, "completion_tokens": c, "total_tokens": t}


def stream_chunks(payload):
    """流式：yield SSE 文本；agent 在后台线程跑，content delta 实时转发。"""
    messages = payload.get("messages") or []
    model = str(payload.get("model") or "xlly-agent")
    hist, user_text = _history(messages)
    hist, _ = _resp_text(hist, "")
    cid = "chatcmpl-" + uuid.uuid4().hex[:24]
    if not user_text.strip():
        yield _chunk(cid, model, {"content": _ti18n("llm.err.no_user_text")},
                     finish="stop")
        yield "data: [DONE]\n\n"
        return

    q = queue.Queue()
    holder = {"final": "", "error": "", "usage": None}

    def hook(ev, data):
        try:
            if ev == "content":
                q.put(("delta", data.get("text") or ""))
            elif ev == "reasoning":
                # XLLY 的思考增量 → OpenAI 兼容 reasoning_content，DSH 会渲染思考行
                q.put(("reason", data.get("text") or ""))
            elif ev == "usage":
                holder["usage"] = _usage_block(data)
            elif ev == "end":
                q.put(("end", data.get("status", "ok")))
        except Exception:
            pass

    def worker():
        try:
            holder["final"] = run_agent(
                user_text, hist, hook=hook,
                orchestrate=_orchestrate_flag(payload),
            ) or ""
        except Exception as e:                                    # noqa: BLE001
            holder["error"] = str(e)
        finally:
            q.put(("done", ""))

    th = threading.Thread(target=worker, name="xlly-openai-bridge", daemon=True)
    th.start()

    yield _chunk(cid, model, {"role": "assistant"})
    saw_text = False
    saw_reason = False
    deadline = time.time() + _STREAM_TIMEOUT_S
    while time.time() < deadline:
        try:
            kind, val = q.get(timeout=15)
        except queue.Empty:
            yield ": ping\n\n"
            if not th.is_alive():
                break
            continue
        if kind == "delta":
            if val:
                saw_text = True
                yield _chunk(cid, model, {"content": val})
        elif kind == "reason":
            if val:
                saw_reason = True
                yield _chunk(cid, model, {"reasoning_content": val})
        elif kind == "end":
            continue
        elif kind == "done":
            break

    if holder["error"]:
        yield _chunk(cid, model, {"content": "\n[bridge error] " + holder["error"]},
                     finish="stop")
    else:
        if not saw_text:
            final = (holder["final"] or "").strip()
            if final:
                yield _chunk(cid, model, {"content": final})
        yield _chunk(cid, model, {}, finish="stop", usage=holder["usage"])
    yield "data: [DONE]\n\n"
