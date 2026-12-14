# -*- coding: utf-8 -*-
"""T3c/T4：对端 task 回信在 want_task_result 时必须是可校验的 TaskResult。"""
import json
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-taskresult-")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from xlly_harness import config_loader as CL  # noqa: E402
from xlly_harness import config as C  # noqa: E402

C.apply(CL.load())

from xlly_harness.agents_lang import service  # noqa: E402
from xlly_harness.agents_lang import protocol as P  # noqa: E402
from xlly_harness.protocol import contract  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def main():
    print("T3c/T4 对端 TaskResult 回归")
    env = {"id": "t1", "from": "master",
           "extra": {"want_task_result": True}}
    res = {"status": "done", "text": "completed the task",
           "seconds": 1.2, "trace_id": "xl-abc"}
    text = service._task_reply_text(env, res)
    try:
        r = json.loads(text)
    except ValueError as e:
        r = {}
        check("回信是 JSON", False, e)
    else:
        check("回信是 JSON", True)
    check("契约合法", contract.validate_result(r) == [],
          contract.validate_result(r))
    check("done 带证据", bool(r.get("evidence")), r.get("evidence"))
    check("trace_id 保留", r.get("trace_id") == "xl-abc", r.get("trace_id"))
    trace_env = {"id": "t3", "from": "master",
                 "extra": {"want_task_result": True, "trace": "xl-0123456789abcdef"}}
    tr = json.loads(service._task_reply_text(trace_env, res))
    check("回传请求方 trace",
          tr.get("trace_id") == "xl-0123456789abcdef", tr.get("trace_id"))
    plain_env = {"id": "t2", "from": "master", "extra": {}}
    check("未请求时保持纯文本",
          service._task_reply_text(plain_env, res) == "completed the task")
    err = {"status": "error", "text": "boom", "seconds": 0.2}
    er = json.loads(service._task_reply_text(env, err))
    check("error 结果 ok=False", er.get("ok") is False, er)
    check("error 契约合法", contract.validate_result(er) == [],
          contract.validate_result(er))

    # 同步 task 回信（任务在超时内跑完）也必须走 TaskResult，而不是纯文本。
    tenv = P.make("task", text="do it", sender="master",
                  to=service.R.self_name(), task_id="t-sync",
                  extra={"want_task_result": True})
    trep = service.handle_message(tenv, runner=lambda *a, **k: "sync done")
    tr = json.loads(str(trep.get("text") or ""))
    check("同步回信是 TaskResult", contract.validate_result(tr) == [],
          contract.validate_result(tr))
    check("同步回信带 evidence", bool(tr.get("evidence")), tr)
    print()
    if FAILS:
        print("[!!] 失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("[ok] 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
