import sys
sys.path.insert(0, r"D:\Downloads\xlly-diag\src\xlly-harness")
from xlly_harness.llm.client import _sanitize_messages

msgs = [
    {"role": "system", "content": "s"},
    {"role": "user", "content": "u"},
    {"role": "assistant", "content": "", "reasoning_content": "R1",
     "tool_calls": [{"id": "1"}]},
    {"role": "tool", "tool_call_id": "1", "content": "tool out"},
    {"role": "assistant", "content": "final", "reasoning_content": "R2"},
]
out = _sanitize_messages(msgs)
for i, m in enumerate(out):
    has_tc = "有" if m.get("tool_calls") else "无"
    print("  [%d] role=%-9s rc=%-6r tool_calls=%s"
          % (i, m.get("role"), m.get("reasoning_content"), has_tc))

keep_tc = out[2].get("reasoning_content") == "R1"
keep_last = out[4].get("reasoning_content") == "R2"
print()
print("  带 tool_calls 的 assistant 保留 reasoning_content:", keep_tc)
print("  最后一条 assistant 保留:", keep_last)
print("  =>", "PASS" if (keep_tc and keep_last) else "FAIL")

# 反例：普通历史 assistant 仍应被清掉（省 token）
msgs2 = [
    {"role": "assistant", "content": "old", "reasoning_content": "OLD"},
    {"role": "user", "content": "u2"},
    {"role": "assistant", "content": "new", "reasoning_content": "NEW"},
]
out2 = _sanitize_messages(msgs2)
print()
print("  普通历史 assistant 被清掉:", out2[0].get("reasoning_content") is None)
print("  最后一条保留:", out2[2].get("reasoning_content") == "NEW")
print("  =>", "PASS" if (out2[0].get("reasoning_content") is None
                        and out2[2].get("reasoning_content") == "NEW") else "FAIL")
