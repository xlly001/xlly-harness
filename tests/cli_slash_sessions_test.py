# -*- coding: utf-8 -*-
"""交互式 /sessions、/switch、/new 的输出与状态回归。

[2026-10-20] 与 `xlly sessions/switch` 对齐后，这里钉住：
  · /sessions 标出当前会话（*）
  · /switch 成功更新 status["session"]
  · /new 成功更新 status["session"]
  · 失败时不动当前会话
"""
import contextlib
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.cli import slash_commands as SC  # noqa: E402

FAILS = []
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def plain(s):
    return ANSI.sub("", s)


class Fake:
    def __init__(self, sessions=("main", "work"), current="work"):
        self._sessions = list(sessions)
        self._current = current
        self.switched = []
        self.created = []

    def sessions(self):
        return {"sessions": list(self._sessions), "current": self._current}

    def switch_session(self, name):
        if name not in self._sessions:
            return {"ok": False, "error": "no such session"}
        self._current = name
        self.switched.append(name)
        return {"ok": True, "session": name}

    def new_session(self, name):
        self._sessions.append(name)
        self._current = name
        self.created.append(name)
        return {"ok": True, "session": name}


def run(client, line, status):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        SC._slash(client, line, status)
    return buf.getvalue()


def check(name, cond, detail=""):
    detail = str(detail)
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


def t1():
    print("T1 /sessions：当前会话带 *，其余留空")
    c = Fake()
    out = run(c, "/sessions", {})
    print(out)
    p = plain(out)
    check("两个会话都在", "main" in p and "work" in p)
    check("当前会话标 *", "[*] work" in p or "[*]work" in p)
    check("非当前会话不标 *", "[ ] main" in p or "[ ]main" in p)


def t2():
    print("T2 /switch：切到已有会话并更新 status")
    c = Fake(current="main")
    st = {"session": "main"}
    out = run(c, "/switch work", st)
    print(out)
    p = plain(out)
    check("提示已切换", "已切换" in p and "work" in p)
    check("status 更新", st.get("session") == "work", st)
    check("后端调用一次", c.switched == ["work"], c.switched)


def t3():
    print("T3 /switch 不存在：报错且 status 不变")
    c = Fake(current="main")
    st = {"session": "main"}
    out = run(c, "/switch nope", st)
    print(out)
    check("有错误提示", "[!!]" in out)
    check("status 没变", st.get("session") == "main", st)
    check("没有切换调用", c.switched == [], c.switched)


def t4():
    print("T4 /new：创建会话并更新 status")
    c = Fake()
    st = {}
    out = run(c, "/new 新会话", st)
    print(out)
    check("提示新会话", "新会话" in plain(out) and "[ok]" in plain(out))
    check("status 更新", st.get("session") == "新会话", st)
    check("后端创建", c.created == ["新会话"], c.created)


def t5():
    print("T5 交互 /help：包含命令行子命令且不重复")
    from xlly_harness.cli.help_text import visible
    text = visible()
    check("有 xlly run", "xlly run" in text)
    check("有 xlly switch", "xlly switch" in text)
    check("有 xlly sessions", "xlly sessions" in text)
    check("只有一段命令行说明", text.count("【命令行") == 1,
          text.count("【命令行"))
    check("路径不再用反斜杠转义", "\\xlly.bat" not in text)


def t6():
    print("T6 未知命令：给出相近命令 + Tab 提示")
    out = run(Fake(), "/s", {})
    print(out)
    check("点明未知命令", "未知命令" in out)
    check("给出 /sessions 建议", "/sessions" in out)
    check("提示 Tab 补全", "Tab" in out)
    from xlly_harness.cli import completion as CP
    line = CP.suggest_line("/s")
    check("实时建议行可用", "匹配" in line and "/sessions" in line, line)


if __name__ == "__main__":
    for fn in (t1, t2, t3, t4):
        fn()
        print()
    print("=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过：/sessions /switch /new 输出与状态一致")