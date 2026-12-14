# -*- coding: utf-8 -*-
"""OpenAI 兼容桥回归（2026-11-03）。

不跑真模型：把 `routes_llm.run_agent` 打桩成会发 content/end 事件的假 agent，
验证：
· 非流式 chat.completion 形状（id/object/choices/usage）；
· messages → 历史转换（system 丢弃、最后 user 作输入、assistant 历史保留）；
· 流式 SSE 片段可被解析、以 [DONE] 收尾、delta 拼接等于最终文本；
· 空 user 文本给可读错误，不崩。
"""
import json
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-oai-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.server import routes_llm as RL  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def fake_agent(user_input, history, hook=None, **kw):
    """模拟 agent：发两段 content + end，返回完整文本。"""
    if hook:
        hook("step", {"n": 1})
        hook("reasoning", {"text": "先想一下…"})
        hook("content", {"text": "你好，"})
        hook("content", {"text": "我是 XLLY。"})
        hook("usage", {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})
        hook("end", {"status": "ok"})
    return "你好，我是 XLLY。"


def t1_nonstream():
    print("[1] 非流式 chat.completion")
    RL.run_agent = fake_agent
    r = RL.completion({"model": "xlly-agent", "messages": [
        {"role": "system", "content": "系统提示（应丢弃）"},
        {"role": "user", "content": "你是谁？"},
    ]})
    check("object=chat.completion", r.get("object") == "chat.completion", r.keys())
    check("choices[0].message.content 正确",
          r["choices"][0]["message"]["content"] == "你好，我是 XLLY。", r["choices"])
    check("usage 字段齐全",
          {"prompt_tokens", "completion_tokens", "total_tokens"} <= set(r.get("usage") or {}))
    check("model 原样回显", r.get("model") == "xlly-agent")
    check("usage 回传真实 token 数",
          (r.get("usage") or {}).get("total_tokens") == 15, r.get("usage"))


def t2_history():
    print("[2] messages → agent 历史 + 编排开关")
    seen = {}

    def spy(user_input, history, hook=None, **kw):
        seen["input"] = user_input
        seen["hist"] = list(history)
        seen["kw"] = dict(kw)
        hook and hook("content", {"text": "ok"})
        return "ok"

    RL.run_agent = spy
    RL.completion({"messages": [
        {"role": "user", "content": "第一轮"},
        {"role": "assistant", "content": "第一轮回答"},
        {"role": "user", "content": [{"type": "text", "text": "第二轮（parts）"}]},
    ]})
    check("system 不进入历史", all(m["role"] != "system" for m in seen["hist"]), seen["hist"])
    check("assistant 历史保留", any(m["role"] == "assistant" for m in seen["hist"]))
    check("最后一条 user 作为本轮输入", seen["input"] == "第二轮（parts）", seen["input"])
    check("默认关闭自编排（桥当模型用，回答要干净）",
          seen["kw"].get("orchestrate") is False, seen["kw"])
    RL.completion({"messages": [{"role": "user", "content": "x"}],
                   "xlly_orchestrate": True})
    check("payload 可显式开启自编排", seen["kw"].get("orchestrate") is True, seen["kw"])


def t3_stream():
    print("[3] 流式 SSE")
    RL.run_agent = fake_agent
    chunks = list(RL.stream_chunks({"model": "xlly-agent", "messages": [
        {"role": "user", "content": "流式测试"},
    ]}))
    text = "".join(chunks)
    check("以 data: [DONE] 收尾", text.rstrip().endswith("data: [DONE]"), text[-80:])
    deltas = []
    finish = None
    for line in text.splitlines():
        if not line.startswith("data: "):
            continue
        body = line[len("data: "):].strip()
        if body == "[DONE]":
            continue
        obj = json.loads(body)
        d = obj["choices"][0].get("delta") or {}
        if d.get("content"):
            deltas.append(d["content"])
        if obj["choices"][0].get("finish_reason"):
            finish = obj["choices"][0]["finish_reason"]
    check("delta 拼接等于完整答复", "".join(deltas) == "你好，我是 XLLY。", deltas)
    check("最后有 finish_reason=stop", finish == "stop", finish)
    reasons = []
    usage = None
    for line in text.splitlines():
        if not line.startswith("data: "):
            continue
        body = line[len("data: "):].strip()
        if body == "[DONE]":
            continue
        obj = json.loads(body)
        d = obj["choices"][0].get("delta") or {}
        if d.get("reasoning_content"):
            reasons.append(d["reasoning_content"])
        if obj.get("usage"):
            usage = obj["usage"]
    check("reasoning 增量已转发（reasoning_content）", "".join(reasons) == "先想一下…", reasons)
    check("最终 chunk 带 usage", (usage or {}).get("total_tokens") == 15, usage)


def t4_empty():
    print("[4] 空 user 文本")
    r = RL.completion({"messages": []})
    check("非流式给可读错误", "error" in r, r)
    out = "".join(RL.stream_chunks({"messages": []}))
    check("流式也给提示且 [DONE] 收尾",
          "没有可用的 user 文本" in out and "[DONE]" in out)


def t5_orchestrate_flag():
    print("[5] orchestrate 开关解析")
    check("默认 False", RL._orchestrate_flag({}) is False)
    for v in (True, "true", "1", "yes", "on", "TRUE"):
        check("开启 %r" % (v,), RL._orchestrate_flag({"xlly_orchestrate": v}) is True)
    for v in (False, "false", "0", "", None, 0):
        check("关闭 %r" % (v,), RL._orchestrate_flag({"xlly_orchestrate": v}) is False)


def main():
    print("[*] OpenAI 兼容桥（离线）")
    t1_nonstream()
    t2_history()
    t3_stream()
    t4_empty()
    t5_orchestrate_flag()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("OpenAI 兼容桥测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
