# -*- coding: utf-8 -*-
"""P2 记忆关系图：三轮对话后能查到「文件 ↔ 配置」的关系。

全程离线：sqlite 落在临时目录，不碰真实数据根、不调模型。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import tmpdir  # noqa: E402

from xlly_harness import config  # noqa: E402
from xlly_harness.memory import graph  # noqa: E402
from xlly_harness.storage import sqlite_conn  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _isolate():
    old = config.ROOT_DIR
    sqlite_conn.close_all()
    config.ROOT_DIR = tmpdir("memory-graph")
    return old


def _restore(old):
    sqlite_conn.close_all()
    config.ROOT_DIR = old


def _tool_call(name, args):
    return {"id": "1", "function": {"name": name,
                                    "arguments": json.dumps(args)}}


def t1_three_turns():
    print("\n[T1] 三轮对话：文件 ↔ 配置关系能被双向查到")
    old = _isolate()
    try:
        t1 = [{"role": "user",
               "content": "把 config.py 的 max_steps 从 60 改成 30"}]
        t2 = [{"role": "assistant",
               "content": "根因是 max_steps 预算太小，已修复 config.py",
               "tool_calls": [_tool_call("read_file", {"path": "config.py"})]}]
        t3 = [{"role": "user", "content": "那个 max_steps 配置跟哪个模块有关？"}]
        s1 = graph.record_messages("s", "t1", t1)
        s2 = graph.record_messages("s", "t2", t2)
        s3 = graph.record_messages("s", "t3", t3)
        check("三轮都写入了实体", s1["entities"] >= 2 and s2["entities"] >= 2,
              (s1, s2))
        check("第三轮有 mention", s3["mentions"] >= 1, s3)
        st = graph.stats()
        check("三张表都有数据",
              st["entity"] >= 3 and st["relation"] >= 2 and st["mention"] >= 4, st)
        a = graph.recall("config.py")
        b = graph.recall("max_steps")
        check("config.py 能召回到 max_steps",
              any(x["name"] == "max_steps" and x["depth"] == 1 for x in a), a)
        check("max_steps 能召回到 config.py",
              any(x["name"] == "config.py" and x["depth"] == 1 for x in b), b)
        snap = graph.snapshot(20)
        rel = {(r["src"], r["rel"], r["dst"]) for r in snap["relations"]}
        check("关系表里有 config.py→max_steps",
              ("config.py", "related", "max_steps") in rel, rel)
        check("关系权重随重复出现累加",
              any(r["weight"] >= 2.0 for r in snap["relations"] if
                  r["src"] == "config.py" and r["dst"] == "max_steps"),
              snap["relations"])
        check("工具关系是 uses",
              ("read_file", "uses", "config.py") in rel, rel)
        check("实体种类正确",
              {e["name"]: e["kind"] for e in snap["entities"]}.get("config.py")
              == "file")
    finally:
        _restore(old)


def t2_noise_and_limits():
    print("\n[T2] 过程日志不建实体；mention 可溯源删除")
    old = _isolate()
    try:
        noise = [{"role": "tool",
                  "content": "step 1 ok\nstep 2 ok\n" + "日志行\n" * 300}]
        st = graph.record_messages("s", "noise", noise)
        check("纯过程日志 0 实体", st["entities"] == 0, st)
        ok = graph.record_messages("s", "t", [
            {"role": "user", "content": "看 README.md 与 server.port"}])
        check("文档与点号配置键被抽出", ok["entities"] >= 2, ok)
        check("按名字删实体", graph.delete_entity("README.md") is True)
        check("删除后召回不到", not any(
            x["name"] == "README.md" for x in graph.recall("README.md")))
    finally:
        _restore(old)


def t3_windows_path():
    print("\n[T3] Windows 路径归一为 /，不会出现反斜杠实体")
    old = _isolate()
    try:
        graph.record_messages("s", "win", [
            {"role": "user", "content": r"改 C:\xlly\src\app.py 里的 retries"}])
        rows = graph.recall("app.py")
        names = [x["name"] for x in rows]
        check("路径实体使用正斜杠", "C:/xlly/src/app.py" in names, names)
    finally:
        _restore(old)


def t4_cli_view():
    print("\n[T4] CLI/TUI 共用分派：/memory graph [查询]")
    import io
    from contextlib import redirect_stdout
    from xlly_harness.cli import cmd_impl
    old = _isolate()
    try:
        graph.record_messages("s", "t", [
            {"role": "user",
             "content": "确认 config.py 的 max_steps 与 server.py 相关"}])
        buf = io.StringIO()
        with redirect_stdout(buf):
            cmd_impl._cmd_memory("graph", "config.py")
        out = buf.getvalue()
        check("关系图查询有输出", "config.py" in out, out[:80])
        check("1-hop 邻居也显示", "max_steps" in out, out[:200])
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            cmd_impl._cmd_memory("graph", "")
        check("无查询时显示快照", "记忆关系图" in buf2.getvalue(), buf2.getvalue()[:80])
    finally:
        _restore(old)


if __name__ == "__main__":
    t1_three_turns()
    t2_noise_and_limits()
    t3_windows_path()
    t4_cli_view()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("P2 记忆关系图测试全部通过（离线）")
    sys.exit(0)
