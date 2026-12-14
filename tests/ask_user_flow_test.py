"""ask_user 端到端流程测试：短提问 / 长提问。

用「假前端」顶替真实 repl：
  1. 装一个 fake hook，替 ask_user 收事件、渲染提问框；
  2. 把用户输入喂给真实的 _route_input 分流；
  3. 走 submit_answer 唤醒，检查 ask_user 返回文案。

这样整条链路（事件 -> 渲染 -> 分流 -> 解析 -> 返回）都能离线复现，
不依赖真人敲键盘，也不依赖常驻进程热更新。

跑法：python tests/ask_user_flow_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.tools import ask_tools as A
from xlly_harness.cli import repl as R

# [2026-10-01 P4] 环境前置检查：全部权限档位下 ask_user 被设计成
# 「不打扰用户、直接让 agent 自行拍板」，本测试断言的
# 「提问 -> 分流 -> 回答」链路前提不成立，直接跳过而不是报假红。
from xlly_harness.safety import permission as _perm
if _perm.get_level() == "full":
    print("=" * 72)
    print("[跳过] 当前权限档位为「全部权限」（full）")
    print("       ask_user 在该档位下被设计为直接返回、不打扰用户，")
    print("       本测试的流程断言不适用。要跑它请先切到 auto 或 manual。")
    print("=" * 72)
    sys.exit(0)


class _Size:
    def __init__(self, cols):
        self.columns = cols


def _set_cols(cols):
    os.get_terminal_size = lambda *a, **k: _Size(cols)


R_RESULTS = []


def rec(k, v):
    R_RESULTS.append((k, v))


def run_case(name, question, options, answers, allow=True, cols=72):
    """跑一个提问用例。

    answers 可以是单个字符串（一次输入），也可以是列表：
    列表表示用户被打回后重输，按顺序逐条喂给分流，直到某条被接受。
    返回 (ask_user 返回值, 提问框文本, 分流动作列表)。
    """
    if isinstance(answers, str):
        answers = [answers]
    got = {}
    seen = {"routes": []}

    def fake_hook(event, payload):
        rec(name + ".event", event)
        got.update(payload)
        st = {"active": True, "question": payload["question"],
              "options": payload["options"],
              "allow_input": payload["allow_input"]}
        for a in answers:
            if not st["active"]:
                break
            act, val = R._route_input(a, st)
            seen["routes"].append(act)
            if act == "answer":
                A.submit_answer(val)
                return
            if act == "interrupt":
                A.cancel_wait()
                return
            # reject：真实前端会提示重输，这里继续喂下一条
        # 全部输入都被打回且没有逃生 -> 当作空回复
        A.submit_answer("")

    A.set_hook(fake_hook, "turn-test")
    try:
        out = A.ask_user(question=question, options=options,
                         allow_input=allow, timeout=3)
    finally:
        A.clear_hook()

    _set_cols(cols)
    box = R._ask_box(got.get("question", question),
                     got.get("options", []),
                     got.get("allow_input", allow))
    return out, box, seen["routes"]


def check_box_width(name, box, cols):
    """提问框每一行的显示宽度都不能超过终端宽度。"""
    worst = 0
    over = 0
    for ln in box.split("\n"):
        w = R._dw(ln)
        worst = max(worst, w)
        if w > cols:
            over += 1
    rec(name + ".box_worst_width", worst)
    rec(name + ".box_overflow_lines", over)
    return over == 0


SHORT_Q = "先改哪个模块喵"
SHORT_OPTS = "先修分流逻辑|先补测试覆盖"

LONG_Q = ("主人，人家把两套改法都捋了一遍：一套是只动前端分流、"
          "风险小但后端仍可能收到多余插话；另一套是前后端一起收紧、"
          "彻底但要多改一个文件。这两条路后面维护成本差挺多的，"
          "所以人家想先问清楚主人倾向哪种喵")
LONG_OPTS = ("只动前端分流，改动面小、今天就能验完|前后端一起收紧，"
             "彻底但要多动一个文件、需要重跑全量回归|先不动，"
             "人家把两种方案的取舍写成对比再说")

# (用例名, 问题, 选项, 输入序列, allow_input)
CASES = [
    # —— 短提问 ——
    ("short_num", SHORT_Q, SHORT_OPTS, "2", True),
    ("short_free", SHORT_Q, SHORT_OPTS, "都不对，我想先看日志", True),
    ("short_noopt", "主人想让人家先做啥喵", "", "先把日志翻出来看看", True),
    ("short_locked_retry", SHORT_Q, SHORT_OPTS, ["随便说点啥", "2"], False),
    # —— 长提问 ——
    ("long_num", LONG_Q, LONG_OPTS, "1", True),
    ("long_free", LONG_Q, LONG_OPTS, "第三种，先写对比", True),
    ("long_locked_retry", LONG_Q, LONG_OPTS, ["人家不知道", "3"], False),
    ("long_locked_escape", LONG_Q, LONG_OPTS, ["人家不知道", "取消"], False),
    ("long_badnum_retry", LONG_Q, LONG_OPTS, ["9", "2"], True),
]

print("=" * 72)
print("ask_user 端到端流程测试（短提问 / 长提问）")
print("=" * 72)

runs = {}
for name, q, o, ans, allow in CASES:
    out, box, routes = run_case(name, q, o, ans, allow, cols=72)
    runs[name] = (out, box, routes)
    print("\n--- [%s] 输入=%r allow_input=%s" % (name, ans, allow))
    print("  分流动作 : %s" % " -> ".join(routes))
    print("  返回值   : %s" % out)
    ok = check_box_width(name, box, 72)
    print("  框宽检查 : %s" % ("通过" if ok else "超宽!!"))

EXPECT = {
    "short_num": ("用户选择第 2 项", ["answer"]),
    "short_free": ("用户自定义回答", ["answer"]),
    "short_noopt": ("用户回答：", ["answer"]),
    "short_locked_retry": ("用户选择第 2 项", ["reject", "answer"]),
    "long_num": ("用户选择第 1 项", ["answer"]),
    "long_free": ("用户自定义回答", ["answer"]),
    "long_locked_retry": ("用户选择第 3 项", ["reject", "answer"]),
    "long_badnum_retry": ("用户选择第 2 项", ["reject", "answer"]),
}
for name, (frag, routes_want) in EXPECT.items():
    out, box, routes = runs[name]
    rec(name + ".reply", frag in out)
    rec(name + ".routes", routes == routes_want)

# 逃生用例单独看：不许自由输入时，非选项文字被打回，再回「取消」能中断
_esc = runs["long_locked_escape"]
rec("long_locked_escape.first_reject", _esc[2][:1] == ["reject"])
rec("long_locked_escape.escaped", "取消" not in _esc[0] or "空回复" in _esc[0])

print("\n" + "=" * 72)
print("短提问渲染样例")
print("=" * 72)
print(runs["short_num"][1])
print("\n" + "=" * 72)
print("长提问渲染样例（问题与选项都超一行）")
print("=" * 72)
print(runs["long_num"][1])

print("\n" + "=" * 72)
bad = 0
for k, v in R_RESULTS:
    good = v if isinstance(v, bool) else True
    if not good:
        bad += 1
    print("%-36s %-12s %s" % (k, v, "ok" if good else "FAIL"))
print("=" * 72)
print("结果：%d 项检查，%d 项失败" % (len(R_RESULTS), bad))
print("=" * 72)

# [2026-10-01 P4] 退出码：此前只打印统计、从不返回非 0，于是
# run_tests.sh 永远看不到它失败（这个测试等于没接进 CI）。现在失败即 1。
sys.exit(1 if bad else 0)
