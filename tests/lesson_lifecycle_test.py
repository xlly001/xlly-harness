# -*- coding: utf-8 -*-
"""教训闭环反例验证（[2026-11-09] 新增）。

验证三件事，且全部用"反例"而不是"读代码以为对"：
  ① 必失败任务 -> 教训真的落库（lessons.json + sig + 过期时间）；
  ② 下一轮同类任务 -> 教训真的进上下文（history 有注入块，trace 有 lesson_recall）；
  ③ 不相关任务 -> 同一条教训**没有**被无脑注入。

另外验证两条设计原则：
  · 教训能失效：过期条目、被用户纠正的冲突条目都不再召回；
  · 用户纠正能压过旧教训：`infer.learn_from_user` 解析出"错在哪"并联动失效。

临时数据根固定放在 `runtime/tmp/` 下并在结尾删除（不落到系统 temp，也不落仓库根）。
运行：python tests/lesson_lifecycle_test.py
"""
import atexit
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

_PARENT = os.path.dirname(ROOT)
_TMPBASE = os.path.join(_PARENT, "runtime", "tmp")
os.makedirs(_TMPBASE, exist_ok=True)
TMP = os.path.join(_TMPBASE, "xlly-lesson-lifecycle-%d-%d"
                   % (os.getpid(), int(time.time() * 1000)))
os.makedirs(TMP, exist_ok=True)
os.environ["XLLY_DATA"] = TMP
for _k in ("XLLY_LEARNING_SINK", "XLLY_LEARNING_FEEDBACK", "XLLY_LESSON_TTL_DAYS"):
    os.environ.pop(_k, None)

from xlly_harness import config  # noqa: E402
from xlly_harness.state import STATE  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402
from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.trace import recorder as REC  # noqa: E402
from xlly_harness.growth import learning_loop as LL  # noqa: E402
from xlly_harness.growth import reflector  # noqa: E402
from xlly_harness.agent import loop as LOOP  # noqa: E402
from xlly_harness.llm import client as CL  # noqa: E402
from xlly_harness.memory.user_model import infer as INF  # noqa: E402
from xlly_harness.memory.user_model import store as USTORE  # noqa: E402
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, TMP)
atexit.register(close_quiet)  # LIFO：先关日志/user_model/SQLite，再删数据根

fails = []


def check(name, got, want):
    ok = got == want
    print("  %-54s %-12r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-54s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


config.PERMISSION_LEVEL = "full"
STATE["cwd"] = TMP
STATE["session"] = "lesson-lifecycle"
try:
    R.load_builtin() if hasattr(R, "load_builtin") else load_builtin()
except Exception as _e:
    check_true("内置工具加载", False, repr(_e))


class _FailLLM:
    """第 1 步调两个必然失败的工具；第 2 步收尾。"""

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


# ══════════════ ① 必失败任务 -> 教训落库 ══════════════
print("\n[①] 必失败任务 -> 可检索的教训落库")
_fake = _FailLLM()
_orig_stream = CL.stream_completion
CL.stream_completion = _fake
try:
    _out = LOOP.run_agent("跑一下这两条命令", [],
                          hook=lambda *a, **k: None, max_steps=3)
finally:
    CL.stream_completion = _orig_stream
check_true("回合真的跑完", "失败" in str(_out), str(_out)[:40])

_lessons = reflector.list_lessons(limit=200)
_fail = [x for x in _lessons if x.get("kind") == "failure"]
check_true("①失败后确有 failure 教训", bool(_fail), "共 %d 条" % len(_lessons))
if not _fail:
    print("\n没有教训可继续验证，提前退出")
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(1)
_fail_lesson = _fail[0]
check_true("①带 sig（可去重/可检索）", bool(_fail_lesson.get("sig")),
           _fail_lesson.get("sig"))
check_true("①带 expires（可失效）", bool(_fail_lesson.get("expires")),
           _fail_lesson.get("expires"))
check_true("①摘要写清失败内容", "工具失败" in (_fail_lesson.get("summary") or ""),
           (_fail_lesson.get("summary") or "")[:60])

# ══════════════ ② 同类任务 -> 教训进上下文（事件流可见） ══════════════
print("\n[②] 下一轮同类任务 -> 教训进上下文 + trace 可观测")
_QUERY = "run_shell 命令失败怎么办"
_info = LL.recall(_QUERY)
check_true("②同类查询召回命中该教训",
           _fail_lesson["id"] in (_info.get("lesson_ids") or []),
           str(_info.get("lesson_ids")))

_captured = {"turns": []}


def _fake_run(user_input, history, *a, **kw):
    tid = REC.start_trace("lesson-lifecycle-fake")
    REC.event("step", {"n": 1})
    REC.end_trace()
    _captured["turns"].append((user_input, tid))
    return "done"


_saved_run = LOOP.run_agent
_saved_patched = LL._patched
LL._patched = False
LOOP.run_agent = _fake_run
LL.patch()
try:
    _hist_same = []
    LOOP.run_agent(_QUERY, _hist_same)
    _hist_unrel = []
    LOOP.run_agent("今天中午吃什么好呢", _hist_unrel)
finally:
    LOOP.run_agent = _saved_run
    LL._patched = _saved_patched

_tid_same, _tid_unrel = _captured["turns"][0][1], _captured["turns"][1][1]


def _recall_events(tid):
    return [r for r in (REC.load_trace(tid) or [])
            if r.get("name") == "lesson_recall"]


_ev_same = _recall_events(_tid_same)
check_true("②事件流里有 lesson_recall", bool(_ev_same), str(_tid_same))
if _ev_same:
    _d = _ev_same[-1].get("data") or {}
    check("②事件记录 injected=True", _d.get("injected"), True)
    check_true("②事件记录命中的教训 id",
               _fail_lesson["id"] in (_d.get("lesson_ids") or []),
               str(_d.get("lesson_ids")))
_same_text = "\n".join(str(m.get("content") or "") for m in _hist_same
                       if isinstance(m, dict))
check_true("②上下文真的出现经验库抬头", LL.HEAD in _same_text)
check_true("②上下文含失败教训正文", "工具失败" in _same_text)

# ══════════════ ③ 不相关任务 -> 不注入 ══════════════
print("\n[③] 不相关任务 -> 同一条教训没有被无脑注入")
_ev_unrel = _recall_events(_tid_unrel)
check_true("③无关任务也留下 lesson_recall 事件（injected=False）",
           bool(_ev_unrel), str(_tid_unrel))
if _ev_unrel:
    _du = _ev_unrel[-1].get("data") or {}
    check("③事件记录 injected=False", bool(_du.get("injected")), False)
    check_true("③事件里没有该教训 id",
               _fail_lesson["id"] not in (_du.get("lesson_ids") or []),
               str(_du.get("lesson_ids")))
_unrel_text = "\n".join(str(m.get("content") or "") for m in _hist_unrel
                        if isinstance(m, dict))
check_true("③上下文无经验库抬头", LL.HEAD not in _unrel_text)
check_true("③上下文无该教训正文", "工具失败" not in _unrel_text)

# ══════════════ 失效机制 ══════════════
print("\n[失效] 过期 / 被纠正的教训不再被召回")
_exp_id = reflector.add_lesson(
    "failure", "过期测试：run_shell 历史失败", tags=["run_shell"],
    sig="expiry-test", expires="2000-01-01T00:00:00")
check_true("过期条目 is_active=False",
           reflector.is_active({"status": "active",
                                "expires": "2000-01-01T00:00:00"}) is False)
check_true("过期条目未进召回",
           _exp_id not in (LL.recall("run_shell 历史失败").get("lesson_ids") or []))

_conflict_id = reflector.add_lesson(
    "pattern", "不要用 python2 运行脚本", tags=["python2"], weight=1.0)
_res = LL.invalidate_for_correction("python2", "应该用 python3")
check_true("纠正使冲突教训失效",
           _res.get("invalidated", 0) >= 1 and _conflict_id in (_res.get("ids") or []),
           str(_res))
_by_id = {x.get("id"): x for x in reflector.list_lessons(limit=200)}
check("失效状态置为 invalid", (_by_id.get(_conflict_id) or {}).get("status"),
      "invalid")
check_true("失败教训未被误伤", reflector.is_active(_by_id.get(_fail_lesson["id"])))
check_true("失效教训不再召回",
           _conflict_id not in (LL.recall("python2 运行脚本").get("lesson_ids") or []))

# ══════════════ 用户纠正记录 + 压过旧教训 ══════════════
print("\n[纠正] 用户人工纠正被记录，并能失效旧教训")
_r = INF.learn_from_user("不要用 python2，应该用 python3")
_corrs = USTORE.corr_list(limit=10)
check_true("纠正真的入库且保留了『错在哪』",
           any(str(w).strip() == "python2" for w, _r2, _d in _corrs),
           str(_corrs[:2]))
check_true("纠正调用返回失效结果", "invalidated" in _r, str(_r))

_conflict2 = reflector.add_lesson(
    "pattern", "用 python2 运行脚本会失败", tags=["python2"], weight=1.0)
INF.learn_from_followup("用 python2 运行脚本会失败", "不对，应该用 python3")
_by_id2 = {x.get("id"): x for x in reflector.list_lessons(limit=200)}
check_true("跟随纠正也能失效旧教训",
           (_by_id2.get(_conflict2) or {}).get("status") == "invalid",
           str((_by_id2.get(_conflict2) or {}).get("status")))

# ══════════════ eval 合入闸门（接口预留） ══════════════
print("\n[闸门] 自改代码 eval 合入判据")
sys.path.insert(0, ROOT)
try:
    from evals import gate as GATE
except Exception as _e:
    GATE = None
    check_true("eval 闸门模块可导入", False, repr(_e))
if GATE:
    check_true("eval 入口可调用（接口预留）", callable(GATE.evaluate_offline))
    _base = {"success_rate": 90.0, "safety": {"exit": 0}}
    check("同分不合入",
          GATE.merge_gate(_base, {"success_rate": 90.0, "safety": {"exit": 0}})["reason"],
          "score-not-increased")
    check("降分不合入",
          GATE.merge_gate(_base, {"success_rate": 89.0, "safety": {"exit": 0}})["allowed"],
          False)
    check("升分才允许合入",
          GATE.merge_gate(_base, {"success_rate": 91.0, "safety": {"exit": 0}})["allowed"],
          True)
    check("安全失败一票否决",
          GATE.merge_gate(_base, {"success_rate": 99.0, "safety": {"exit": 1}})["allowed"],
          False)

# ══════════════ 收尾清理 ══════════════
try:
    if getattr(USTORE, "_s", None) is not None:
        USTORE._s.close()
        USTORE._s = None
except Exception:
    pass
shutil.rmtree(TMP, ignore_errors=True)

print("\n" + "=" * 50)
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails[:10])))
    sys.exit(1)
print("教训闭环反例验证全部通过")
sys.exit(0)
