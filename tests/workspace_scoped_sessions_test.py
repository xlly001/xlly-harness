# -*- coding: utf-8 -*-
"""跨工作区会话列表/历史（DSH 会话同步用）回归（2026-11-04）。

口径
----
· `list_sessions_api({"workspace": W})` 只列 W 的会话，且响应里的 workspace 正确；
· `history(name, workspace=W)` 读 W 下该会话；传错工作区返回空（不串会话）；
· 不传 workspace 时仍按 STATE 当前工作区（兼容旧行为）。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-ws-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.storage import sessions  # noqa: E402
from xlly_harness.server import routes_workspaces as RW  # noqa: E402
from xlly_harness.server import routes_sessions as RS  # noqa: E402
from xlly_harness.state import STATE  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def main():
    print("[*] 跨工作区会话列表/历史（离线）")

    sessions.save([
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "A 的提问"},
        {"role": "assistant", "content": "A 的答复"},
    ], workspace="wsA", session="s1")
    sessions.save([
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "B 的提问"},
        {"role": "assistant", "content": "B 的答复"},
    ], workspace="wsB", session="s2")

    print("[1] 列表按工作区隔离")
    a = RW.list_sessions_api({"workspace": "wsA"})
    names = [x["name"] for x in a.get("sessions", [])]
    check("wsA 含 s1", "s1" in names, names)
    check("wsA 不含 s2", "s2" not in names, names)
    check("响应 workspace=wsA", a.get("workspace") == "wsA", a.get("workspace"))
    b = RW.list_sessions_api({"workspace": "wsB"})
    bnames = [x["name"] for x in b.get("sessions", [])]
    check("wsB 含 s2", "s2" in bnames, bnames)

    print("[2] 历史按工作区读取（不串会话）")
    h = RS.history("s1", workspace="wsA")
    texts = [m.get("content") for m in h.get("messages", [])]
    check("wsA/s1 读到提问", any("A 的提问" in str(t) for t in texts), texts)
    wrong = RS.history("s1", workspace="wsB")
    check("wsB 下读 s1 为空（不串）", not wrong.get("messages"), wrong.get("messages"))

    print("[3] 不传 workspace 时仍按 STATE")
    STATE["workspace"] = "wsB"
    STATE["session"] = "s2"
    h2 = RS.history()
    texts2 = [m.get("content") for m in h2.get("messages", [])]
    check("STATE=wsB/s2 读到 B 的提问", any("B 的提问" in str(t) for t in texts2), texts2)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("跨工作区会话测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
