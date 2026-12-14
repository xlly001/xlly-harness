# -*- coding: utf-8 -*-
"""命令面第一批：`xlly run` / `xlly sessions`（[2026-10-20] 新增）。

本套件钉住的是**对外契约**，不是实现细节：

  · 分发层：空参数/未知参数必须交回 REPL（默认行为不变），已知子命令返回退出码；
  · 输出形态：text 只有正文、--json 是单个可解析对象、--jsonl 一行一个事件；
  · 退出码：0 成功 / 2 用法 / 3 后端不可用 / 4 任务失败 / 130 中断；
  · 会话寻址：--session 不存在则新建、--resume 不存在必须报错（不许静默退回
    别的会话）、--resume last 用后端当前会话；
  · 管道输入：非 TTY 时提示词从 stdin 读；
  · Ctrl+C：先请后端中断回合，再以 130 退出。

全程离线：用假客户端替换 `run_cmd.CLIENT_FACTORY`，不启动后端、不调模型。
运行：python tests/cli_run_test.py
"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.cli import entry, run_cmd  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


# ══════════════════════════════════════════════════════
# 假客户端：只实现 run_cmd 用到的那几个方法
# ══════════════════════════════════════════════════════
class FakeClient:
    def __init__(self, sessions=None, current="main", events=None,
                 chat_result=None, create_result=None, stream_raises=False):
        self._sessions = list(sessions if sessions is not None else ["main"])
        self._current = current
        self._events = list(events or [])
        self._chat_result = chat_result
        self._create_result = create_result
        self._stream_raises = stream_raises
        self.chat_calls = []
        self.interrupts = []
        self.created = []

    def sessions(self):
        items = []
        for n in self._sessions:
            if isinstance(n, dict):
                items.append(dict(n))
            else:
                items.append({"name": n, "msgs": 2})
        return {"workspace": "default", "current": self._current,
                "sessions": items}

    def switch_session(self, name):
        if name not in self._sessions:
            return {"ok": False, "error": "no such session"}
        self._current = name
        return {"ok": True, "session": name, "current": name}

    def new_session(self, name):
        self.created.append(name)
        if self._create_result is not None:
            return self._create_result
        self._sessions.append(name)
        return {"ok": True, "session": name}

    def chat(self, text, session=None):
        self.chat_calls.append((text, session))
        if self._chat_result is not None:
            return self._chat_result
        return {"ok": True, "turn_id": "turn-1",
                "session": session or self._current}

    def stream(self, turn_id, timeout=600, poll_interval=0.2, on_idle=None):
        for ev, data in self._events:
            yield ev, data
        if self._stream_raises:
            raise KeyboardInterrupt

    def interrupt(self, turn_id):
        self.interrupts.append(turn_id)
        return {"ok": True}


def _factory(client, alive=True):
    def f(spawn=True, log=None):
        return client, alive
    return f


def _run(argv, client, alive=True):
    """跑一次 cmd_run，返回 (rc, stdout, stderr)。"""
    out, err = io.StringIO(), io.StringIO()
    old = run_cmd.CLIENT_FACTORY
    run_cmd.CLIENT_FACTORY = _factory(client, alive)
    try:
        rc = run_cmd.cmd_run(argv, out=out, err=err)
    finally:
        run_cmd.CLIENT_FACTORY = old
    return rc, out.getvalue(), err.getvalue()


def _events(text="你好", status="ok"):
    """正常回合的事件序列：start -> content 分片 -> usage -> end。"""
    evs = [("start", {"turn_id": "turn-1", "session": "main"})]
    for i in range(0, len(text), 2):
        evs.append(("content", {"text": text[i:i + 2]}))
    evs.append(("usage", {"prompt_tokens": 10, "completion_tokens": 2,
                          "total_tokens": 12}))
    evs.append(("end", {"turn_id": "turn-1", "status": status}))
    return evs


# ══════════════════════════════════════════════════════
# T1 分发层
# ══════════════════════════════════════════════════════
def t1_dispatch():
    print("\n[T1] 分发层：不认识的参数交回 REPL，已知子命令给退出码")
    check("空参数返回 None（仍进交互界面）", entry.dispatch([]) is None)
    check("未知参数返回 None", entry.dispatch(["--nonsense"]) is None)
    # [2026-10-25 适配] `xlly --help` 自 D6.1 起是已知命令：打印帮助并退出 0
    # （CLI 惯例）。旧断言把它当"不认识的参数"期望交回 REPL —— 已过时。
    old = sys.stdout
    buf = io.StringIO()
    sys.stdout = buf
    try:
        rc_help = entry.dispatch(["--help"])
    finally:
        sys.stdout = old
    check("--help 返回 0（已知命令）", rc_help == 0, rc_help)
    check("--help 打印了帮助文本", bool(buf.getvalue().strip()),
          buf.getvalue().strip()[:80])
    check("未知子命令返回 None", entry.dispatch(["frobnicate"]) is None)

    from xlly_harness import __version__
    old = sys.stdout
    buf = io.StringIO()
    sys.stdout = buf
    try:
        rc = entry.dispatch(["version"])
    finally:
        sys.stdout = old
    check("version 退出码 0", rc == 0, rc)
    check("version 带真实版本号", __version__ in buf.getvalue(),
          buf.getvalue().strip())

    old = sys.stdout
    buf = io.StringIO()
    sys.stdout = buf
    try:
        rc = entry.dispatch(["help"])
    finally:
        sys.stdout = old
    txt = buf.getvalue()
    check("help 退出码 0", rc == 0, rc)
    check("help 里四个子命令都在",
          all(k in txt for k in ("run", "sessions", "version", "help")),
          txt.splitlines()[:6])


# ══════════════════════════════════════════════════════
# T2 text 输出
# ══════════════════════════════════════════════════════
def t2_run_text():
    print("\n[T2] text 模式：stdout 只有正文，退出码 0")
    c = FakeClient(events=_events("你好"))
    rc, out, err = _run(["-p", "打个招呼"], c)
    check("退出码 0", rc == 0, rc)
    check("stdout 只有正文 + 换行", out == "你好\n", repr(out))
    check("提示词原样传给后端",
          c.chat_calls and c.chat_calls[0][0] == "打个招呼", c.chat_calls)
    check("未指定会话时交给后端当前会话", c.chat_calls[0][1] is None)


# ══════════════════════════════════════════════════════
# T3 JSON 输出
# ══════════════════════════════════════════════════════
def t3_run_json():
    print("\n[T3] --json：结束时一个可解析对象，字段齐全")
    c = FakeClient(events=_events("你好"))
    rc, out, err = _run(["--json", "-p", "x"], c)
    check("退出码 0", rc == 0, rc)
    try:
        data = json.loads(out)
    except Exception as e:                                       # noqa: BLE001
        check("JSON 可解析", False, "%s: %r" % (e, out))
        return
    check("JSON 可解析", isinstance(data, dict))
    check("ok=true", data.get("ok") is True)
    check("text 完整", data.get("text") == "你好")
    check("status=ok", data.get("status") == "ok")
    check("usage 保留", (data.get("usage") or {}).get("total_tokens") == 12)
    check("session 回填", data.get("session") == "main")
    check("workspace 回填", data.get("workspace") == "default")
    check("turn_id 回填", data.get("turn_id") == "turn-1")


# ══════════════════════════════════════════════════════
# T4 JSONL 输出
# ══════════════════════════════════════════════════════
def t4_run_jsonl():
    print("\n[T4] --jsonl：一行一个事件，顺序与后端一致")
    c = FakeClient(events=_events("abcd"))
    rc, out, err = _run(["--jsonl", "-p", "x"], c)
    check("退出码 0", rc == 0, rc)
    lines = [json.loads(l) for l in out.splitlines() if l.strip()]
    check("每行一个 JSON", len(lines) >= 4, len(lines))
    check("事件名齐全",
          {l.get("event") for l in lines} >= {"start", "content", "end"})
    check("每行都有 seq/data",
          all("seq" in l and "data" in l for l in lines))
    text = "".join(l["data"].get("text", "") for l in lines
                   if l.get("event") == "content")
    check("内容分片有序拼回", text == "abcd", text)


# ══════════════════════════════════════════════════════
# T5 退出码
# ══════════════════════════════════════════════════════
def t5_exit_codes():
    print("\n[T5] 退出码契约：error=4 / max_steps=4 / 没有 end=4")
    c = FakeClient(events=[("error", {"error": "boom"}),
                           ("end", {"status": "error"})])
    rc, out, err = _run(["--json", "-p", "x"], c)
    data = json.loads(out)
    check("error 事件 -> 退出码 4", rc == 4, rc)
    check("ok=false", data.get("ok") is False)
    check("errors 带原因", "boom" in (data.get("errors") or []))

    c = FakeClient(events=[("end", {"status": "max_steps"})])
    rc, _, _ = _run(["-p", "x"], c)
    check("end=max_steps -> 退出码 4", rc == 4, rc)

    c = FakeClient(events=[("content", {"text": "半截"})])
    rc, out, _ = _run(["--json", "-p", "x"], c)
    data = json.loads(out)
    check("没有 end 事件 -> 退出码 4", rc == 4, rc)
    check("状态标成 timeout", data.get("status") == "timeout", data.get("status"))
    c = FakeClient(events=[("content", {"text": "半截"})])
    rc, _out, err = _run(["-p", "x"], c)
    check("超时文本提示明确", "超时" in err and "--timeout" in err, err[-160:])


# ══════════════════════════════════════════════════════
# T6 后端不可用
# ══════════════════════════════════════════════════════
def t6_backend_down():
    print("\n[T6] 后端不可用 -> 退出码 3，且给出可照做的提示")
    c = FakeClient()
    rc, out, err = _run(["-p", "x"], c, alive=False)
    check("退出码 3", rc == 3, rc)
    check("stderr 有提示", "后端不可用" in err, err.strip()[:80])
    check("没有发请求", not c.chat_calls)


# ══════════════════════════════════════════════════════
# T7 会话寻址
# ══════════════════════════════════════════════════════
def t7_session_resolution():
    print("\n[T7] 会话寻址：--session 新建 / --resume 必须已存在 / last")
    c = FakeClient(sessions=["main"], current="main", events=_events("ok"))
    rc, out, err = _run(["--session", "新会话", "-p", "x"], c)
    check("--session 不存在则新建", c.created == ["新会话"], c.created)
    check("chat 用新会话", c.chat_calls[0][1] == "新会话", c.chat_calls)

    c = FakeClient(sessions=["main", "old"], current="old")
    rc, out, err = _run(["--resume", "missing", "-p", "x"], c)
    check("--resume 不存在 -> 退出码 2", rc == 2, rc)
    check("不静默退回别的会话", not c.chat_calls)
    check("报错里有会话名", "missing" in err, err.strip())

    c = FakeClient(sessions=["main", "old"], current="old", events=_events("ok"))
    rc, out, err = _run(["--resume", "last", "-p", "x"], c)
    check("--resume last 用后端当前会话",
          c.chat_calls and c.chat_calls[0][1] == "old", c.chat_calls)
    check("--resume last 退出码 0", rc == 0, rc)

    c = FakeClient(sessions=["a", "b"])
    rc, out, err = _run(["--session", "x", "--resume", "y", "-p", "p"], c)
    check("--session 与 --resume 互斥 -> 2", rc == 2, rc)


# ══════════════════════════════════════════════════════
# T8 空提示词
# ══════════════════════════════════════════════════════
def t8_empty_prompt():
    print("\n[T8] 空提示词 -> 退出码 2（不偷偷跑一个空任务）")
    c = FakeClient()
    rc, out, err = _run([], c)
    check("退出码 2", rc == 2, rc)
    check("给用法", "用法" in err, err.strip())
    check("没有发请求", not c.chat_calls)


# ══════════════════════════════════════════════════════
# T9 管道输入
# ══════════════════════════════════════════════════════
def t9_stdin():
    print("\n[T9] 非 TTY：提示词从标准输入读（管道可用）")
    class _Stdin:
        def isatty(self):
            return False

        def read(self):
            return "从管道读的任务\n"

    old = sys.stdin
    sys.stdin = _Stdin()
    try:
        c = FakeClient(events=_events("好"))
        rc, out, err = _run(["--json"], c)
    finally:
        sys.stdin = old
    check("提示词来自 stdin",
          c.chat_calls and c.chat_calls[0][0] == "从管道读的任务", c.chat_calls)
    check("退出码 0", rc == 0, rc)


# ══════════════════════════════════════════════════════
# T10 Ctrl+C
# ══════════════════════════════════════════════════════
def t10_interrupt():
    print("\n[T10] Ctrl+C：先请后端中断回合，再以 130 退出")
    c = FakeClient(events=[("content", {"text": "半"})], stream_raises=True)
    rc, out, err = _run(["-p", "x"], c)
    check("退出码 130", rc == 130, rc)
    check("请后端中断了该回合", c.interrupts == ["turn-1"], c.interrupts)


# ══════════════════════════════════════════════════════
# T11 sessions 子命令
# ══════════════════════════════════════════════════════
def t11_sessions():
    print("\n[T11] xlly sessions：人读清单 / --json 机器读")
    c = FakeClient(sessions=["main", "work"], current="work")
    old = run_cmd.CLIENT_FACTORY
    run_cmd.CLIENT_FACTORY = _factory(c)
    try:
        out, err = io.StringIO(), io.StringIO()
        rc = run_cmd.cmd_sessions([], out=out, err=err)
        text = out.getvalue()
        check("退出码 0", rc == 0, rc)
        check("两个会话都在", "main" in text and "work" in text)
        check("管道输出零 ANSI", "\x1b" not in text)
        check("当前会话带 *", "* work" in text, text.replace("\n", " | "))

        out2 = io.StringIO()
        rc = run_cmd.cmd_sessions(["--json"], out=out2, err=err)
        data = json.loads(out2.getvalue())
        check("--json 可解析", isinstance(data, dict))
        check("--json 形状", data.get("current") == "work"
              and len(data.get("sessions") or []) == 2)

        c2 = FakeClient(sessions=["chat-0101-0001", "zzz",
                                  "chat-0202-0002"],
                        current="chat-0101-0001")
        run_cmd.CLIENT_FACTORY = _factory(c2)
        out3 = io.StringIO()
        rc = run_cmd.cmd_sessions([], out=out3, err=err)
        lines = [ln for ln in out3.getvalue().splitlines()
                 if ln.startswith("  ")]
        check("当前会话置顶", lines and lines[0].lstrip().startswith(
            "* chat-0101-0001"), lines[:2])
        check("最近会话排在自定义名之前",
              len(lines) >= 3 and "chat-0202-0002" in lines[1], lines[:3])
        check("自定义会话名附后", len(lines) >= 3 and "zzz" in lines[2], lines[:3])

        c3 = FakeClient(sessions=[
            {"name": "old", "msgs": 1, "updated": 10 ** 12 - 3600},
            {"name": "new", "msgs": 2, "updated": 10 ** 12},
        ], current="")
        run_cmd.CLIENT_FACTORY = _factory(c3)
        out4 = io.StringIO()
        run_cmd.cmd_sessions([], out=out4, err=err)
        lines = [ln for ln in out4.getvalue().splitlines()
                 if ln.startswith("  ")]
        check("updated 最近优先", len(lines) == 2 and "new" in lines[0], lines)
        check("显示相对时间", any("钟前" in ln or "小时前" in ln or "刚刚" in ln
                                  or "天前" in ln for ln in lines), lines)
    finally:
        run_cmd.CLIENT_FACTORY = old


# ══════════════════════════════════════════════════════
# T12 verbose
# ══════════════════════════════════════════════════════
def t12_verbose():
    print("\n[T12] -v：过程事件进 stderr，stdout 仍只有正文")
    evs = [("thinking", {"text": "想一想"}),
           ("tool_call", {"name": "read_file", "args": {"path": "a"}})]
    evs += _events("好")
    c = FakeClient(events=evs)
    rc, out, err = _run(["-v", "-p", "x"], c)
    check("thinking 进 stderr", "[thinking]" in err, err.strip()[:80])
    check("工具调用进 stderr", "[tool]" in err, err.strip()[:120])
    check("stdout 仍只有正文", out == "好\n", repr(out))


# ══════════════════════════════════════════════════════
# T13 help 深入一层
# ══════════════════════════════════════════════════════
def t13_help():
    print("\n[T13] xlly help run：给出真正的参数说明")
    old = sys.stdout
    buf = io.StringIO()
    sys.stdout = buf
    try:
        rc = entry.dispatch(["help", "run"])
    finally:
        sys.stdout = old
    txt = buf.getvalue()
    check("退出码 0", rc == 0, rc)
    check("说明里有 --output-format", "--output-format" in txt)
    check("说明里有退出码契约", "退出码" in txt)


# ══════════════════════════════════════════════════════
# T14 TTY 正文排版（v1.1）
# ══════════════════════════════════════════════════════
class _TTYOut:
    def __init__(self):
        self.buf = []

    def write(self, s):
        self.buf.append(s)

    def flush(self):
        pass

    def isatty(self):
        return True

    def getvalue(self):
        return "".join(self.buf)


def t14_tty_pretty():
    print("\n[T14] TTY：text 模式走 v1.1 正文排版；管道保持原样")
    out, err = _TTYOut(), io.StringIO()
    old = run_cmd.CLIENT_FACTORY
    run_cmd.CLIENT_FACTORY = _factory(
        FakeClient(events=_events("## 标题\n\n正文 **加粗** 和 `代码`\n")))
    try:
        rc = run_cmd.cmd_run(["-p", "x"], out=out, err=err)
    finally:
        run_cmd.CLIENT_FACTORY = old
    txt = out.getvalue()
    print(repr(txt))
    check("退出码 0", rc == 0, rc)
    check("有正文轨道 ▌", "▌" in txt)
    check("标题标记被排版掉", "##" not in txt and "标题" in txt)
    check("内容没丢", "加粗" in txt and "代码" in txt)
    check("stderr 干净", err.getvalue().strip() == "", repr(err.getvalue()))

def t15_live_events():
    print("\n[T15] TTY stderr：过程事件走 v1.1 思考轨道 + 工具卡")
    err = _TTYOut()
    out = io.StringIO()
    clients = FakeClient(events=[
        ("thinking", {"text": "先看看文件内容"}),
        ("tool_call", {"id": "t1", "name": "read_file",
                       "args": {"path": "a.py"}}),
        ("tool_result", {"id": "t1", "name": "read_file", "ok": True,
                         "preview": "print(1)\nprint(2)"}),
        ("content", {"text": "看完了"}),
        ("end", {"status": "ok"}),
    ])
    old = run_cmd.CLIENT_FACTORY
    run_cmd.CLIENT_FACTORY = _factory(clients)
    try:
        rc = run_cmd.cmd_run(["-p", "x"], out=out, err=err)
    finally:
        run_cmd.CLIENT_FACTORY = old
    txt = err.getvalue()
    print(txt)
    check("退出码 0", rc == 0, rc)
    check("思考有正文轨道", "▌" in txt and "先看看文件内容" in txt)
    check("有工具调用卡", "●" in txt and "read_file" in txt)
    check("有结果卡", "⎿" in txt and "成功" in txt)
    check("没有旧 [tool] 前缀", "[tool]" not in txt)
    check("stdout 只有正文", out.getvalue().strip() == "看完了", repr(out.getvalue()))


def t16_live_quiet_when_piped():
    print("\n[T16] stderr 是管道：过程事件保持安静（脚本契约）")
    err = io.StringIO()
    out = io.StringIO()
    clients = FakeClient(events=[
        ("thinking", {"text": "想"}),
        ("tool_call", {"id": "t1", "name": "read_file", "args": {"path": "a"}}),
        ("content", {"text": "好"}),
        ("end", {"status": "ok"}),
    ])
    old = run_cmd.CLIENT_FACTORY
    run_cmd.CLIENT_FACTORY = _factory(clients)
    try:
        rc = run_cmd.cmd_run(["-p", "x"], out=out, err=err)
    finally:
        run_cmd.CLIENT_FACTORY = old
    check("退出码 0", rc == 0, rc)
    check("stderr 无过程输出", err.getvalue().strip() == "", repr(err.getvalue()))
    check("stdout 正文", out.getvalue().strip() == "好", repr(out.getvalue()))

# ══════════════════════════════════════════════════════
# T17-T19 xlly switch
# ══════════════════════════════════════════════════════
def t17_switch_ok():
    print("\n[T17] xlly switch <已有会话>：切换成功并改变当前会话")
    c = FakeClient(sessions=["main", "work"], current="main")
    old = run_cmd.CLIENT_FACTORY
    run_cmd.CLIENT_FACTORY = _factory(c)
    out, err = io.StringIO(), io.StringIO()
    try:
        rc = run_cmd.cmd_switch(["work"], out=out, err=err)
    finally:
        run_cmd.CLIENT_FACTORY = old
    print(out.getvalue())
    check("退出码 0", rc == 0, rc)
    check("提示已切换", "已切换" in out.getvalue() and "work" in out.getvalue())
    check("后端当前会话已变", c._current == "work", c._current)
    check("stderr 为空", err.getvalue().strip() == "", repr(err.getvalue()))


def t18_switch_missing():
    print("\n[T18] xlly switch 不存在的会话：退出码 2 + 给新建提示")
    c = FakeClient(sessions=["main"], current="main")
    old = run_cmd.CLIENT_FACTORY
    run_cmd.CLIENT_FACTORY = _factory(c)
    out, err = io.StringIO(), io.StringIO()
    try:
        rc = run_cmd.cmd_switch(["nope"], out=out, err=err)
    finally:
        run_cmd.CLIENT_FACTORY = old
    check("退出码 2", rc == 2, rc)
    check("错误说明会话不存在", "没有这个会话" in err.getvalue())
    check("提示用 run --session 新建", "--session" in err.getvalue())
    check("当前会话没被改", c._current == "main")
    c2 = FakeClient(sessions=[
        {"name": "s%02d" % i, "msgs": i, "updated": 10 ** 12 - i}
        for i in range(10)], current="s00")
    run_cmd.CLIENT_FACTORY = _factory(c2)
    out2, err2 = io.StringIO(), io.StringIO()
    try:
        rc = run_cmd.cmd_switch(["nope"], out=out2, err=err2)
    finally:
        run_cmd.CLIENT_FACTORY = old
    e = err2.getvalue()
    check("提示总数", "共 10 个" in e, e[-120:])
    check("最近优先截断到 8 个", "s07" in e and "s08" not in e, e[-160:])


def t19_switch_list():
    print("\n[T19] xlly switch 不带参数：列出会话 + 当前，退出码 2")
    c = FakeClient(sessions=["main", "work"], current="work")
    old = run_cmd.CLIENT_FACTORY
    run_cmd.CLIENT_FACTORY = _factory(c)
    out, err = io.StringIO(), io.StringIO()
    try:
        rc = run_cmd.cmd_switch([], out=out, err=err)
    finally:
        run_cmd.CLIENT_FACTORY = old
    text = out.getvalue()
    check("退出码 2", rc == 2, rc)
    check("列出两个会话", "main" in text and "work" in text)
    check("标出当前会话", "当前会话：work" in text)
    check("stderr 给用法", "xlly switch" in err.getvalue())


# ══════════════════════════════════════════════════════
# T20-T21 会话清单 / switch 的 TTY 配色
# ══════════════════════════════════════════════════════
def _with_color():
    keys = ("NO_COLOR", "XLLY_CLI_COLOR", "XLLY_FORCE_COLOR")
    old = {k: os.environ.get(k) for k in keys}
    os.environ.pop("NO_COLOR", None)
    os.environ["XLLY_CLI_COLOR"] = "256"
    os.environ["XLLY_FORCE_COLOR"] = "1"
    return old


def _restore_env(old):
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def t20_sessions_color():
    print("\n[T20] TTY：sessions 清单用规范角色色；管道仍是纯文本")
    old = _with_color()
    try:
        c = FakeClient(sessions=["main", "work"], current="work")
        oldf = run_cmd.CLIENT_FACTORY
        run_cmd.CLIENT_FACTORY = _factory(c)
        out = _TTYOut()
        try:
            rc = run_cmd.cmd_sessions([], out=out, err=io.StringIO())
        finally:
            run_cmd.CLIENT_FACTORY = oldf
        text = out.getvalue()
        print(repr(text))
        check("退出码 0", rc == 0, rc)
        check("TTY 有 ANSI", "\x1b[" in text)
        check("当前会话标出", "work" in text and "当前会话" in text)
        check("两个会话都在", "main" in text and "work" in text)
    finally:
        _restore_env(old)


def t21_switch_color():
    print("\n[T21] TTY：switch 成功提示用 ok 色；管道零 ANSI")
    old = _with_color()
    try:
        c = FakeClient(sessions=["main", "work"], current="main")
        oldf = run_cmd.CLIENT_FACTORY
        run_cmd.CLIENT_FACTORY = _factory(c)
        out = _TTYOut()
        try:
            rc = run_cmd.cmd_switch(["work"], out=out, err=io.StringIO())
        finally:
            run_cmd.CLIENT_FACTORY = oldf
        text = out.getvalue()
        print(repr(text))
        check("退出码 0", rc == 0, rc)
        check("TTY 有 ANSI", "\x1b[" in text)
        check("目标会话名在", "work" in text)
    finally:
        _restore_env(old)


# ══════════════════════════════════════════════════════
# T22-T24 回合摘要 / --quiet
# ══════════════════════════════════════════════════════
def t22_summary():
    print("\n[T22] TTY：回合结束打一行摘要（耗时/事件/token/会话）")
    out, err = _TTYOut(), _TTYOut()
    c = FakeClient(events=_events("你好"))
    old = run_cmd.CLIENT_FACTORY
    run_cmd.CLIENT_FACTORY = _factory(c)
    try:
        rc = run_cmd.cmd_run(["-p", "x"], out=out, err=err)
    finally:
        run_cmd.CLIENT_FACTORY = old
    txt = err.getvalue()
    print(repr(txt))
    check("退出码 0", rc == 0, rc)
    check("有回合完成", "回合完成" in txt)
    check("有耗时", "s" in txt and "事件" in txt)
    check("有 token", "tok" in txt)
    check("有会话名", "会话 work" in txt or "会话 main" in txt)


def t23_quiet():
    print("\n[T23] --quiet：TTY 下也不打印过程事件与摘要")
    out, err = _TTYOut(), _TTYOut()
    c = FakeClient(events=[
        ("thinking", {"text": "想"}),
        ("tool_call", {"id": "t1", "name": "read_file", "args": {"path": "a"}}),
        ("content", {"text": "好"}),
        ("end", {"status": "ok"}),
    ])
    old = run_cmd.CLIENT_FACTORY
    run_cmd.CLIENT_FACTORY = _factory(c)
    try:
        rc = run_cmd.cmd_run(["--quiet", "-p", "x"], out=out, err=err)
    finally:
        run_cmd.CLIENT_FACTORY = old
    check("退出码 0", rc == 0, rc)
    check("stderr 为空（无过程/摘要）", err.getvalue().strip() == "",
          repr(err.getvalue()))
    check("stdout 仍有正文", "好" in out.getvalue())


def t24_summary_only_tty():
    print("\n[T24] stdout 不是 TTY：不打摘要，正文保持原样")
    out, err = io.StringIO(), _TTYOut()
    c = FakeClient(events=_events("好"))
    old = run_cmd.CLIENT_FACTORY
    run_cmd.CLIENT_FACTORY = _factory(c)
    try:
        rc = run_cmd.cmd_run(["-p", "x"], out=out, err=err)
    finally:
        run_cmd.CLIENT_FACTORY = old
    check("退出码 0", rc == 0, rc)
    check("stderr 无摘要", "回合完成" not in err.getvalue(), repr(err.getvalue()))
    check("stdout 原样", out.getvalue().strip() == "好", repr(out.getvalue()))


def t25_stderr_color():
    print("\n[T25] TTY stderr：错误状态前缀 [!!] 按 error 色")
    old = _with_color()
    try:
        out, err = _TTYOut(), _TTYOut()
        c = FakeClient(events=[("error", {"error": "boom"}),
                               ("end", {"status": "error"})])
        oldf = run_cmd.CLIENT_FACTORY
        run_cmd.CLIENT_FACTORY = _factory(c)
        try:
            rc = run_cmd.cmd_run(["-p", "x"], out=out, err=err)
        finally:
            run_cmd.CLIENT_FACTORY = oldf
        text = err.getvalue()
        print(repr(text))
        check("退出码 4", rc == 4, rc)
        check("错误前缀还在", "[!!]" in text)
        check("TTY 有 ANSI", "\x1b[" in text)
        check("错误文案在", "boom" in text)
    finally:
        _restore_env(old)


if __name__ == "__main__":
    t1_dispatch()
    t2_run_text()
    t3_run_json()
    t4_run_jsonl()
    t5_exit_codes()
    t6_backend_down()
    t7_session_resolution()
    t8_empty_prompt()
    t9_stdin()
    t10_interrupt()
    t11_sessions()
    t12_verbose()
    t13_help()
    t14_tty_pretty()
    t15_live_events()
    t16_live_quiet_when_piped()
    t17_switch_ok()
    t18_switch_missing()
    t19_switch_list()
    t20_sessions_color()
    t21_switch_color()
    t22_summary()
    t23_quiet()
    t24_summary_only_tty()
    t25_stderr_color()

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("命令面第一批（run/sessions）契约测试全部通过")
    sys.exit(0)
