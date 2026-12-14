# -*- coding: utf-8 -*-
"""T3/T4 契约回归：TaskResult 验签 + Delivery 证据闸门。"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from xlly_harness.protocol import contract as C  # noqa: E402
from xlly_harness.agents_lang import protocol as P  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def main():
    print("T3/T4 契约回归")
    ev = [{"kind": "shell", "cmd": "python tests/x_test.py", "out": "ok"}]

    # ── T3 TaskResult ───────────────────────────────────────
    r = C.make_result(True, "完成", ev, worker="local", trace_id="xl-a")
    check("TaskResult 合法", C.validate_result(r) == [], C.validate_result(r))
    check("TaskResult 空证据 ok=True 被拒",
          bool(C.validate_result(C.make_result(True, "完成", []))),
          C.validate_result(C.make_result(True, "完成", [])))
    check("TaskResult 失败可无证据",
          C.validate_result(C.make_result(False, "", [], error="失败")) == [])
    # 走真实路径：TaskResult 放进 reply.text，由 agents_lang 信封签名。
    env = P.make("reply", text=C.encode(r), sender="a", to="b")
    env["sig"] = P.sign(env, "k")
    loaded = P.load(env)
    ok, why = P.verify(loaded, loaded.get("sig", ""), "k")
    got = json.loads(loaded.get("text") or "") if ok else None
    check("验签并解析成功", ok and got is not None and not why, why)
    check("结果字段还原", isinstance(got, dict) and got.get("result") == "完成"
          and got.get("worker") == "local", got)
    check("解析后 TaskResult 合法",
          isinstance(got, dict) and C.validate_result(got) == [],
          C.validate_result(got) if isinstance(got, dict) else got)
    bad = dict(loaded)
    bad["text"] = str(bad.get("text") or "").replace("完成", "伪造")
    ok2, why2 = P.verify(bad, bad.get("sig", ""), "k")
    check("篡改 text 验签失败", not ok2, why2)
    ok3, why3 = P.verify(loaded, loaded.get("sig", ""), "wrong")
    check("错误口令验签失败", not ok3, why3)

    # ── T4 Delivery ─────────────────────────────────────────
    d = C.make_delivery({"task_id": "so-1", "trace_id": "xl-a"}, "完成", ev)
    check("Delivery ticket 正确", d.get("ticket") == C.TICKET, d)
    check("Delivery 合法", C.validate(d) == [], C.validate(d))
    check("Delivery 空证据被拒",
          bool(C.validate(C.make_delivery({"task_id": "so-1"}, "完成", []))),
          C.validate(C.make_delivery({"task_id": "so-1"}, "完成", [])))
    d2 = dict(d)
    d2["ticket"] = "bad"
    check("Delivery 错 ticket 被拒", bool(C.validate(d2)), C.validate(d2))

    print()
    if FAILS:
        print("[!!] 失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("[ok] 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
