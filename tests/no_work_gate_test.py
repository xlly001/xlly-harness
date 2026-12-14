# -*- coding: utf-8 -*-
"""「空手结束」闸测试（离线假 LLM，不联网）。

由来（用户实测原话）："有时候啥也没干就结束了"。形态是：整个回合**一次工具都没调用**，
答复里却声称"已完成/已修复/已解决" —— 没有任何实测证据的"完成"。

闸的规矩（与其它闸同一套）：
  · 第一次发现 → **注入一句提示、重来一次**（只一次，防死循环）；
  · 拗过一次还是如此 → 不再拦，但**如实标注**（note："本轮未调用任何工具"）；
  · **不许误伤**普通闲聊：没声称完成就不管。

运行：python tests/no_work_gate_test.py
"""
import json
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-nowork-")
os.environ["XLLY_DATA"] = _TMP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import config_loader as CL  # noqa: E402
from xlly_harness import config as C  # noqa: E402

C.apply(CL.load())

from xlly_harness.agent import loop as LOOP  # noqa: E402
from xlly_harness.llm import client as LLM  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _run(replies, text="帮我把那个 bug 修了"):
    """跑一轮：replies 是模型依次给出的答复（最后一条会一直重复）。"""
    events = []

    class _Fake:
        def __init__(self):
            self.calls = 0

        def __call__(self, messages, show=True, track=True, on_delta=None):
            i = min(self.calls, len(replies) - 1)
            self.calls += 1
            r = dict(replies[i])
            r.setdefault("_usage", {"prompt_tokens": 5, "completion_tokens": 5,
                                    "total_tokens": 10})
            return r

    fake = _Fake()
    orig = LLM.stream_completion
    LLM.stream_completion = fake
    try:
        out = LOOP.run_agent(text, [], hook=lambda et, d: events.append((et, d)),
                             max_steps=4)
    finally:
        LLM.stream_completion = orig
    return out, fake.calls, events


def main():
    print("[T1] 空手 + 声称完成 -> 先注入提示重来，再如实标注")
    out, calls, events = _run([{"role": "assistant", "content": "已完成修复，问题解决了。"}])
    kinds = [d.get("kind") for et, d in events if et == "warning"]
    notes = [str(d.get("text") or "") for et, d in events if et == "note"]
    check("触发了 no_work 警告", "no_work" in kinds, kinds)
    check("注入提示后重来过（模型被调用 2 次）", calls == 2, calls)
    check("最终如实标注「未调用任何工具」",
          any("未调用任何工具" in n for n in notes), notes[:2])

    print("\n[T2] 空手但**没**声称完成（普通闲聊）-> 不许误伤")
    _out2, calls2, events2 = _run([{"role": "assistant", "content": "你好呀，本鲸在这儿呢。"}],
                                  text="你好")
    check("一次就结束（没有多余重来）", calls2 == 1, calls2)
    check("没有 no_work 警告",
          not any(d.get("kind") == "no_work" for et, d in events2 if et == "warning"))
    check("没有「未调用任何工具」的标注",
          not any("未调用任何工具" in str(d.get("text") or "") for et, d in events2))

    print("\n[T3] 真调了工具 + 声称完成 -> 不算空手")
    tool_step = {"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function",
         "function": {"name": "run_shell", "arguments": json.dumps({"command": "echo ok"})}}]}
    _out3, calls3, events3 = _run([tool_step, {"role": "assistant", "content": "已修复完成。"}])
    check("有工具调用时不触发空手闸",
          not any(d.get("kind") == "no_work" for et, d in events3 if et == "warning"),
          [d for et, d in events3 if et == "warning"])
    check("模型被调用 2 次（工具步 + 收尾步）", calls3 == 2, calls3)

    print("\n[T4] 干过活但结尾太短 -> 触发「交代不清」闸（用户口径：输出不能太少）")
    many_tools = {"role": "assistant", "content": None, "tool_calls": [
        {"id": "c%d" % i, "type": "function",
         "function": {"name": "run_shell", "arguments": json.dumps({"command": "echo %d" % i})}}
        for i in range(3)]}
    _o4, calls4, ev4 = _run([many_tools, {"role": "assistant", "content": "已处理。"}])
    kinds4 = [d.get("kind") for et, d in ev4 if et == "warning"]
    check("触发 thin_report 警告", "thin_report" in kinds4, kinds4)
    check("注入提示后重来过（模型被调用 3 次）", calls4 == 3, calls4)

    long_reply = ("做了这些：用 shell 跑了三条 echo 命令，结果都是 ok；"
                  "过程中第二条曾因引号写法报错，改成单引号之后通过；"
                  "结论是三种写法都能跑通；"
                  "遗留：还没在 Windows 的 cmd 下验证同样的写法，"
                  "需要用户确认是否要我接着验证。")
    _o5, calls5, ev5 = _run([many_tools, {"role": "assistant", "content": long_reply}])
    check("交代清楚了就不再拦（模型只调 2 次）", calls5 == 2, calls5)
    check("没有 thin_report 警告",
          not any(d.get("kind") == "thin_report" for et, d in ev5 if et == "warning"))

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("「空手结束」+「交代不清」闸测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
