# -*- coding: utf-8 -*-
"""真·步级续跑（P3-D-2）的离线回归。

口径
----
· `step_injection()`：step_journal 回放 + 配对校验；合法才返回 messages；
· 合法 → `build_continue_prompt()`（上下文已回放，只要核对现场 + 接着干）；
· 非法/缺失 → 自动退回 P3-B 的精确重放提示词，并在结果里写明原因；
· `routes_chat._apply_resume_messages()` 注入时再次做最小配对/长度保护；
· 注入只在「读历史之后、记 graph_start 之前」，不改其它回合行为。

纯离线：临时数据根 + 桩 `_submit`，不启动服务、不调模型。
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.boot import journal as J  # noqa: E402
from xlly_harness.boot import resume as R  # noqa: E402
from xlly_harness.storage import step_journal as SJ  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.dir = tempfile.mkdtemp(prefix="xlly-inject-")
        config.ROOT_DIR = self.dir
        J._CACHE["data"] = None
        return self.dir

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        J._CACHE["data"] = None
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


def _messages():
    return [
        {"role": "user", "content": "跑个任务"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function",
             "function": {"name": "run_shell", "arguments": "{\"cmd\":\"ls\"}"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "a.py\nb.py"},
    ]


def _make_pending(turn_id, pid=999999):
    """造一份「进程已死」的 journal（pending() 才会认）。"""
    J.begin(turn_id, "main", "default", "跑个任务")
    p = os.path.join(config.ROOT_DIR, "running_turn.json")
    with open(p, "r", encoding="utf-8") as f:
        d = json.load(f)
    d["pid"] = pid
    d["attempt"] = 0
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    J.read_fresh()


def _write_journal(turn_id, messages):
    SJ.begin(turn_id, "main", "default", "跑个任务")
    st = {"turn": turn_id, "n": 0}
    SJ.record_from(st, messages, 1)


# ── 1. step_injection 校验 ──────────────────────────────
def t1_step_injection():
    print("[1] step_injection：合法回放、非法退回")
    with _Env():
        _write_journal("t-good", _messages())
        msgs, why = R.step_injection({"turn_id": "t-good"})
        check("合法日志回放 3 条", msgs is not None and len(msgs) == 3, why)
        _write_journal("t-bad", [{"role": "tool", "tool_call_id": "nope",
                                  "content": "x"}])
        msgs2, why2 = R.step_injection({"turn_id": "t-bad"})
        check("配对不合法 -> 退回并说明原因",
              msgs2 is None and "日志不可用" in why2, why2)
        msgs3, why3 = R.step_injection({})
        check("没有 turn_id -> 退回", msgs3 is None and "turn_id" in why3, why3)


# ── 2. 续跑提示词 ───────────────────────────────────────
def t2_prompt():
    print("[2] build_continue_prompt：短提示词，且能被识别为续接轮")
    p = R.build_continue_prompt({"step": 7, "last_tool": "run_shell",
                                 "last_content": "列出文件"})
    check("说明上下文已回放", "上下文已回放" in p, p[:200])
    check("含步号与动作", "第 7 步" in p and "run_shell" in p)
    check("含关键禁令", "restart_safely" in p)
    check("可被 is_resume_prompt 识别", R.is_resume_prompt(p))


# ── 3. check_and_resume：注入路径 ───────────────────────
def t3_inject_path():
    print("[3] check_and_resume：合法日志 -> inject 且带上消息")
    with _Env():
        _make_pending("turn-inj")
        _write_journal("turn-inj", _messages())
        captured = {}

        def fake_submit(text, session, workspace, interactive=False,
                        attempt=0, messages=None):
            captured.update({"text": text, "session": session,
                             "workspace": workspace, "attempt": attempt,
                             "messages": list(messages or [])})
            return "turn-x"

        old = R._submit
        R._submit = fake_submit
        try:
            res = R.check_and_resume(force=True, verbose=False)
        finally:
            R._submit = old
        check("resumed 且 mode=inject", res.get("resumed") and res.get("mode") == "inject", res)
        check("注入了 3 条消息", len(captured.get("messages") or []) == 3,
              captured.get("messages"))
        check("提示词是「上下文已回放」版", "上下文已回放" in captured.get("text", ""))
        check("返回注入条数", res.get("injected") == 3, res.get("injected"))


# ── 4. check_and_resume：非法时退回重放 ─────────────────
def t4_fallback_path():
    print("[4] check_and_resume：日志不合法 -> 退回精确重放")
    with _Env():
        _make_pending("turn-fb")
        _write_journal("turn-fb", [{"role": "tool", "tool_call_id": "nope",
                                    "content": "x"}])
        captured = {}

        def fake_submit(text, session, workspace, interactive=False,
                        attempt=0, messages=None):
            captured.update({"text": text, "messages": list(messages or [])})
            return "turn-y"

        old = R._submit
        R._submit = fake_submit
        try:
            res = R.check_and_resume(force=True, verbose=False)
        finally:
            R._submit = old
        check("仍然续接（mode=replay）",
              res.get("resumed") and res.get("mode") == "replay", res)
        check("没有注入消息", captured.get("messages") == [])
        check("提示词退回续接要求版", "续接要求" in captured.get("text", ""))
        check("结果写明跳过原因", bool(res.get("inject_skipped")), res.get("inject_skipped"))


# ── 5. routes_chat 注入保护 ─────────────────────────────
def t5_apply_guard():
    print("[5] _apply_resume_messages：合法注入、非法整批放弃")
    from xlly_harness.server import routes_chat as RC

    class _T:
        resume_messages = _messages()

    h = []
    n = RC._apply_resume_messages(_T(), h)
    check("合法注入 3 条", n == 3 and len(h) == 3, (n, h))

    class _Bad:
        resume_messages = [{"role": "tool", "tool_call_id": "nope", "content": "x"}]

    h2 = []
    n2 = RC._apply_resume_messages(_Bad(), h2)
    check("非法配对整批放弃", n2 == 0 and h2 == [], (n2, h2))

    class _Many:
        resume_messages = [{"role": "user", "content": "x" * 10}] * 300

    h3 = []
    n3 = RC._apply_resume_messages(_Many(), h3)
    check("条数上限 200", n3 == 200, n3)

    class _Long:
        resume_messages = [{"role": "user", "content": "y" * 9000}]

    h4 = []
    n4 = RC._apply_resume_messages(_Long(), h4)
    check("单条截断 8000", n4 == 1 and len(h4[0]["content"]) == 8000,
          (n4, len(h4[0]["content"]) if h4 else 0))

    class _Huge:
        resume_messages = [{"role": "user", "content": "z" * 9000}] * 300

    h5 = []
    n5 = RC._apply_resume_messages(_Huge(), h5)
    check("总字符上限：整批放弃", n5 == 0 and h5 == [], (n5, len(h5)))


def main():
    print("[*] 真·步级续跑（离线）")
    t1_step_injection()
    t2_prompt()
    t3_inject_path()
    t4_fallback_path()
    t5_apply_guard()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("步级续跑测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
