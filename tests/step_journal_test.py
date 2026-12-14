# -*- coding: utf-8 -*-
"""逐步历史日志（P3-D 第一刀）的离线回归。

口径
----
· 一回合一个 JSONL：begin 头行 + 每条新增消息一行（system 不记、reasoning 剥掉）；
· `record_from(state, history, step)` 增量落盘，不重复写；
· `load()` 原样回放并做 **assistant.tool_calls ↔ tool 结果配对校验**；
· 崩溃时写了一半的最后一行跳过，不否定前面全部内容；
· 单条超长正文截断并标注；`XLLY_STEP_JOURNAL=0` 可整体关闭；
· `agent/loop.py` 的接线（begin/record 两个小钩子）也能用。

纯离线：临时数据根，不调模型。
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.state import STATE  # noqa: E402
from xlly_harness.storage import step_journal as S  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __init__(self, disabled=False):
        self.disabled = disabled

    def __enter__(self):
        self.old_root = config.ROOT_DIR
        self.dir = tempfile.mkdtemp(prefix="xlly-sj-")
        config.ROOT_DIR = self.dir
        self.old_env = os.environ.get("XLLY_STEP_JOURNAL")
        if self.disabled:
            os.environ["XLLY_STEP_JOURNAL"] = "0"
        else:
            os.environ.pop("XLLY_STEP_JOURNAL", None)
        self.old_state = {k: STATE.get(k) for k in
                          ("turn_id", "session", "workspace")}
        return self.dir

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old_root
        if self.old_env is None:
            os.environ.pop("XLLY_STEP_JOURNAL", None)
        else:
            os.environ["XLLY_STEP_JOURNAL"] = self.old_env
        for k, v in self.old_state.items():
            if v is None:
                STATE.pop(k, None)
            else:
                STATE[k] = v
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


def _turn():
    return [
        {"role": "system", "content": "S"},
        {"role": "user", "content": "跑个任务"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function",
             "function": {"name": "run_shell", "arguments": "{\"cmd\":\"ls\"}"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "a.py\nb.py"},
    ]


# ── 1. 回放与配对 ───────────────────────────────────────
def t1_roundtrip():
    print("[1] 落盘后原样回放；system 不记；配对合法")
    with _Env():
        S.begin("turn-1", "main", "default", "跑个任务")
        st = {"turn": "turn-1", "n": 0}
        S.record_from(st, _turn(), 1)
        d = S.load("turn-1")
        check("ok", d["ok"], d["errors"])
        check("记了 3 条（system 被跳过）", len(d["messages"]) == 3,
              len(d["messages"]))
        check("角色顺序正确",
              [m["role"] for m in d["messages"]] == ["user", "assistant", "tool"])
        check("tool_calls 带上 id 与参数",
              d["messages"][1]["tool_calls"][0]["id"] == "c1"
              and "ls" in d["messages"][1]["tool_calls"][0]["function"]["arguments"])
        check("meta 有会话与步号",
              d["meta"]["session"] == "main" and d["meta"]["last_step"] == 1,
              d["meta"])


# ── 2. 增量不重复 ───────────────────────────────────────
def t2_incremental():
    print("[2] 增量落盘：只记新消息")
    with _Env():
        S.begin("turn-2", "main", "default", "t")
        h = _turn()
        st = {"turn": "turn-2", "n": 0}
        S.record_from(st, h, 1)
        check("第一次 n 推进", st["n"] == len(h), st["n"])
        h.append({"role": "assistant", "content": "做完了"})
        S.record_from(st, h, 2)
        S.record_from(st, h, 3)
        d = S.load("turn-2")
        check("没有重复", len(d["messages"]) == 4, len(d["messages"]))
        check("最后一轮补记了", d["messages"][-1]["content"] == "做完了")


# ── 3. 配对校验 ─────────────────────────────────────────
def t3_validate():
    print("[3] 配对校验：孤立 tool 结果 / 悬空 tool_call 都报错")
    bad1 = [{"role": "tool", "tool_call_id": "nope", "content": "x"}]
    check("孤立 tool 结果被逮到", any("找不到调用" in e for e in S.validate(bad1)),
          S.validate(bad1))
    bad2 = [{"role": "assistant", "content": "", "tool_calls": [
        {"id": "c9", "type": "function",
         "function": {"name": "x", "arguments": "{}"}}]}]
    check("悬空 tool_call 被逮到", any("没有对应结果" in e for e in S.validate(bad2)),
          S.validate(bad2))
    check("合法序列无错误", S.validate(_turn()[1:]) == [])


# ── 4. 崩溃半行容错 ─────────────────────────────────────
def t4_partial_line():
    print("[4] 最后一行写一半：跳过它，前面仍可回放")
    with _Env():
        S.begin("turn-4", "main", "default", "t")
        st = {"turn": "turn-4", "n": 0}
        S.record_from(st, _turn(), 1)
        p = S.path("turn-4")
        with open(p, "a", encoding="utf-8") as f:
            f.write('{"kind":"msg","step":2,"msg":{"role":"ass')
        d = S.load("turn-4")
        check("仍然 ok", d["ok"], d["errors"])
        check("坏行没进来", len(d["messages"]) == 3, len(d["messages"]))


# ── 5. 截断 / 关闭 / 清理 ────────────────────────────────
def t5_limits():
    print("[5] 超长截断；关闭开关；prune/clear")
    with _Env():
        S.begin("turn-5", "main", "default", "t")
        big = "x" * (S.MAX_MSG_CHARS + 100)
        st = {"turn": "turn-5", "n": 0}
        S.record_from(st, [{"role": "user", "content": big}], 1)
        d = S.load("turn-5")
        check("超长正文被截断", d["messages"][0]["content"].endswith("…（截断）"))
    with _Env(disabled=True):
        check("关闭后 begin 返回空", S.begin("turn-x") == "")
        check("关闭后没有文件", not os.path.exists(S.path("turn-x")))
    with _Env():
        for i in range(3):
            S.begin("turn-p%d" % i)
        keep = S.turns(limit=2)
        check("turns 只列最近", len(keep) == 2, keep)
        check("clear 删得掉", S.clear(keep[0]) and not os.path.exists(S.path(keep[0])))


# ── 6. loop 接线钩子 ────────────────────────────────────
def t6_loop_hooks():
    print("[6] 回合旁路钩子（turn_support）")
    # [2026-11-03 预算收口] 两个钩子从 agent/loop.py 下沉到 agent/turn_support.py
    # （loop.py 顶到 1200 行文件预算）；行为与调用时序不变。
    from xlly_harness.agent import turn_support as L
    with _Env():
        STATE["turn_id"] = "turn-loop"
        STATE["session"] = "main"
        STATE["workspace"] = "default"
        # 真实时序：begin 发生在「本轮 user 消息刚进 history」之后，
        # 随后每步再把新增的 assistant/tool 消息补记进去。
        base = _turn()[:2]
        sj = L.step_journal_begin("跑个任务", base)
        check("钩子拿到 turn", bool(sj) and sj.get("turn") == "turn-loop", sj)
        L.step_journal_record(sj, _turn(), 1)
        d = S.load("turn-loop")
        check("钩子写入可回放", d["ok"] and len(d["messages"]) == 3, d["errors"])


def main():
    print("[*] 逐步历史日志（离线）")
    t1_roundtrip()
    t2_incremental()
    t3_validate()
    t4_partial_line()
    t5_limits()
    t6_loop_hooks()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("逐步历史日志测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
