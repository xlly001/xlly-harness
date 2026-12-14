"""向用户提问：真机体验脚本（短提问 / 长提问）。

跟 xlly 终端里那条链路用的是同一套函数：
  - R._ask_box      渲染提问框（repl 里就是它画的）
  - R._route_input  分流用户输入（回答 / 中断 / 插话）
  - A.ask_user      真实的提问工具，返回值就是 agent 拿到的文案

唯一不同的是提问框由本脚本直接打印，不经过 xlly 主循环。
所以主人在这里看到什么，真机里就是什么。

跑法：
    python demos/ask_demo.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import repl as R
from xlly_harness.tools import ask_tools as A

# —— 两个场景：一问短、一问长 ——
SHORT_Q = "先改哪个模块喵"
SHORT_OPTS = ["先修分流逻辑", "先补测试覆盖"]

LONG_Q = ("主人，人家把两套改法都捋了一遍：一套是只动前端分流、"
          "风险小但后端仍可能收到多余插话；另一套是前后端一起收紧、"
          "彻底但要多改一个文件。这两条路后面维护成本差挺多的，"
          "所以人家想先问清楚主人倾向哪种喵")
LONG_OPTS = ["只动前端分流，改动面小、今天就能验完",
             "前后端一起收紧，彻底但要多动一个文件、需要重跑全量回归",
             "先不动，人家把两种方案的取舍写成对比再说"]


def make_frontend(label, header=True):
    """造一个「真前端」：装进 ask_user 的 hook，负责画框、读输入、回传答案。"""

    def frontend(event, payload):
        if header:
            print("\n" + "-" * 60)
            print("场景：%s" % label)
            print("-" * 60)
        state = {"active": True,
                 "question": payload["question"],
                 "options": payload["options"],
                 "allow_input": payload["allow_input"]}
        while state["active"]:
            print(R._ask_box(state["question"], state["options"],
                             state["allow_input"]))
            try:
                raw = input(" > ").strip()
            except (EOFError, KeyboardInterrupt):
                A.cancel_wait()
                return
            act, val = R._route_input(raw, state)
            if act == "answer":
                A.submit_answer(val)
                return
            if act == "interrupt":
                A.cancel_wait()
                return
            if act == "noop":
                # 空输入：真机里就是什么都不做，重新把框画一遍
                continue
            # reject：真实前端在这里只是提示重输，不提交
            print("\n  [!!] %s，请重新输入" % val)

    return frontend


def run(label, question, options, allow_input):
    A.set_hook(make_frontend(label), "demo-turn")
    try:
        out = A.ask_user(question=question, options="|".join(options),
                         allow_input=allow_input, timeout=600)
    finally:
        A.clear_hook()
    print("\n  -> agent 拿到的结果：" + out)
    return out


print("=" * 60)
print("向用户提问 · 真机体验")
print("=" * 60)
print("提示：直接输选项编号，或输一段自己的想法；")
print("      想放弃就输「取消」。只许选选项的问题，")
print("      输别的文字会被打回让你重输。")

run("短提问（问题一行、两个选项）", SHORT_Q, SHORT_OPTS, True)
run("长提问（问题和选项都会折行、只许选不能自由输入）",
    LONG_Q, LONG_OPTS, False)

print("\n" + "=" * 60)
print("两个场景都跑完了喵。")
print("=" * 60)
