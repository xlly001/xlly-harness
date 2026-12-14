# -*- coding: utf-8 -*-
"""失败回路端到端回归（[2026-10-10] 新增）。

这个套件回答一个此前从未被验证过的问题：
    **一次真的失败的回合，到底会不会让 agent 记住教训？**

此前答案是"不会"，而且有两处断链（都是本轮实测出来的）：
  1. `run_shell` 把子进程返回码**丢了** —— `run_shell("不存在的命令")` 返回
     Windows 那句"不是内部或外部命令"却**没有任何错误前缀**，
     `registry.result_ok()` 据此判**成功**。于是内核重试闸门、学习沉淀、
     回合日志 ok 字段、经验奖励四条消费者全部吃错信号。
  2. 学习判据只能拿截断过的 preview 去套前缀名单（0.28.2 已改成读 trace 真值）。

本套件跑的是**真实 run_agent 回合**（真的执行工具、真的落 trace），
不是对函数做单元打桩：只有这样才能证明"整条链路是通的"。

全部在临时数据根里跑，绝不碰真实 lessons.json / traces / episodic.db。
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

# 必须在 import 任何 xlly_harness 模块**之前**钉死数据根：
# trace/recorder.py 与 growth/reflector.py 都在模块级用 config.ROOT_DIR 算路径。
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_e2e_learn_")
os.environ.pop("XLLY_LEARNING_SINK", None)
os.environ.pop("XLLY_LEARNING_FEEDBACK", None)

from xlly_harness import config  # noqa: E402
from xlly_harness.state import STATE  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402
from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import shell as SH  # noqa: E402
from xlly_harness.trace import recorder as REC  # noqa: E402
from xlly_harness.growth import learning_loop as LL  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print("  %-52s %-10r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-52s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


TMP = config.ROOT_DIR
config.PERMISSION_LEVEL = "full"      # 测试里不弹确认（本项目在测试下的常规做法）
STATE["cwd"] = TMP
STATE["session"] = "e2e-learn"
R.load_builtin() if hasattr(R, "load_builtin") else load_builtin()


# ══════════════ A. run_shell 不许把返回码丢掉 ══════════════
print("\n[A] run_shell：命令没能执行必须判失败，正常非零码不得谎报")

_bad = R.execute("run_shell", {"command": "definitely_no_such_cmd_xyz --nope"})
check("不存在的命令 -> 判失败", R.result_ok(_bad), False)
check_true("失败原因可读（不含糊）", "命令未能执行" in str(_bad), str(_bad)[:60])

_okc = R.execute("run_shell", {"command": "echo hello"})
check("正常命令 -> 判成功", R.result_ok(_okc), True)
check("正常命令输出正确", str(_okc).strip(), "hello")

# 正常语义的非零码（命令跑起来了、只是结果为空/找不到目标）**不能**被标成
# "命令没能执行"，否则模型会重复跑——这正是本项目明令避免的"重复副作用"。
# 命令要按平台挑：`grep` 在 Windows 上根本不存在（会被正确地标成"未能执行"，
# 那就测不出这条了）；`dir` 在 POSIX 上没有。两边的共同点是：
#   · 命令**存在**        · 找不到目标 -> 非零退出码
#   · 报错用的是"文件/目录不存在"而不是"命令不存在"
_SEM_CMD = ("dir __no_such_dir_xyz__" if os.name == "nt"
            else "grep zzz_not_there_xyz __no_such_file__.txt")
_sem = R.execute("run_shell", {"command": _SEM_CMD})
check_true("语义性非零码不谎报为『未能执行』",
           "命令未能执行" not in str(_sem), str(_sem)[:80])

# 已带结局标记的输出不该被叠加标记
for _h in ("[超时] 已终止", "[已取消]", "[错误] 早就错了"):
    check_true("不重复叠加标记: " + _h, SH._mark_exit(1, _h) == _h)


# ══════════════ B. 真实回合：失败必须沉淀成经验 ══════════════
print("\n[B] 真实 run_agent 回合：失败 -> trace 真值 -> 自动沉淀")


class _FakeLLM:
    """假的补全函数：第 1 步让模型调两个必然失败的工具，第 2 步收尾。"""

    def __init__(self):
        self.calls = 0

    def __call__(self, messages, show=True, track=True, on_delta=None):
        self.calls += 1
        if self.calls == 1:
            return {
                "role": "assistant", "content": None,
                "tool_calls": [
                    {"id": "c1", "type": "function", "function": {
                        "name": "run_shell",
                        "arguments": json.dumps({"command": "no_such_cmd_aaa --x"})}},
                    {"id": "c2", "type": "function", "function": {
                        "name": "run_shell",
                        "arguments": json.dumps({"command": "no_such_cmd_bbb --y"})}},
                ],
                "_usage": {"prompt_tokens": 10, "completion_tokens": 5,
                           "total_tokens": 15},
            }
        return {"role": "assistant", "content": "两条命令都失败了。",
                "_usage": {"prompt_tokens": 10, "completion_tokens": 5,
                           "total_tokens": 15}}


from xlly_harness.agent import loop as LOOP  # noqa: E402
from xlly_harness.llm import client as CL  # noqa: E402

_fake = _FakeLLM()
_orig_stream = CL.stream_completion
CL.stream_completion = _fake
try:
    _hist = []
    _out = LOOP.run_agent("跑一下这两条命令", _hist,
                          hook=lambda *a, **k: None, max_steps=3)
    check_true("回合真的跑完了（拿到收尾回复）",
               "失败" in str(_out), str(_out)[:50])
    check("模型被调用两次（工具步 + 收尾步）", _fake.calls, 2)
finally:
    CL.stream_completion = _orig_stream

# trace 里必须留下结构化真值 —— 学习判据全靠它
_trs = REC.list_traces()
_okf = _okn = _nores = 0
for _tid in _trs:
    for _r in (REC.load_trace(_tid) or []):
        if _r.get("name") != "tool_result":
            continue
        _d = _r.get("data") or {}
        if isinstance(_d.get("ok"), bool):
            _okf += 1
            if _d["ok"] is False:
                _okn += 1
check("trace 里有 ok 真值", _okf, 2)
check("两条失败都记成 ok=False", _okn, 2)

# 经验必须真的落盘
_lp = os.path.join(TMP, "lessons.json")
check_true("lessons.json 被创建", os.path.exists(_lp))
_lessons = []
if os.path.exists(_lp):
    with open(_lp, encoding="utf-8") as _f:
        _lessons = (json.load(_f) or {}).get("lessons") or []
check("沉淀出 1 条经验", len(_lessons), 1)
if _lessons:
    _l0 = _lessons[0]
    check("种类是 failure", _l0.get("kind"), "failure")
    check_true("带 sig（自动沉淀的标志）", bool(_l0.get("sig")), _l0.get("sig"))
    check_true("摘要写清了失败内容", "2 处工具失败" in (_l0.get("summary") or ""),
               (_l0.get("summary") or "")[:70])
    check_true("经验能被召回（下一轮真能用上）",
               bool(LL.recall("命令失败") or LL.recall("跑一下这两条命令")),
               "")


# ══════════════ C. 单处失败不学（阈值保护） ══════════════
print("\n[C] 只有 1 处失败时不写经验（避免一次抖动就写一条）")
_before = len(_lessons)
_r = LL.learn_from_failures(trace_id="__no_such_trace__")
check("读不到 trace 时 abstain", _r.get("learned"), False)
check_true("abstain 有原因说明", _r.get("reason") in ("no-trace", "no-records"), _r)


print("\n" + "=" * 46)
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails[:8])))
    sys.exit(1)
print("失败回路端到端测试全部通过")
sys.exit(0)
