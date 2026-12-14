# -*- coding: utf-8 -*-
"""R136.83 本地结构化 trace 落盘与回放自测。

覆盖：
  1. 记录字段 / 摘要长度 / 敏感原文不落盘（含反例）
  2. 轮转不丢整条记录（每条记录不跨文件）
  3. 进程被杀留下半行：读取端跳过而不整体失败；新写入自动换文件
  4. 超大单条不撑爆文件上限；超长记录被截断但仍是一整行
  5. 写入失败只计数、不抛异常，日志可见「write failed N times」
  6. 回放报告：每轮工具、耗时分布、失败集中处
  7. 回放只读：目标目录哈希前后不变
  8. event_bus 订阅端必须是 async，且能生成 trace、不泄露原文
  9. 纯标准库 / 无平台特判 / 无 print 的静态自检

运行：
    python tests/trace_test.py
退出码 0 表示全部通过。测试不读写全局 XLLY_DATA，全部使用私有临时目录；
成功时清理临时目录，失败时保留并在末尾打印路径。
"""
import ast
import hashlib
import inspect
import json
import os
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

from xlly_harness.core.event_bus import EventBus  # noqa: E402
from xlly_harness.core.events import ToolCallEvent  # noqa: E402
from xlly_harness.core.trace import (  # noqa: E402
    LABEL_I18N_KEYS,
    MSG_TRACE_WRITE_FAILED,
    SCHEMA,
    TraceEventSubscriber,
    TraceSink,
    read_trace_records,
    render_trace_report,
    replay_trace,
)

BASE = tempfile.mkdtemp(prefix="xlly-trace-core-")
FAILS = []


def check(name, condition, detail=None):
    if condition:
        print("  [ok] %s" % name)
    else:
        FAILS.append({"name": name, "detail": detail})
        print("  [!!] %s  %r" % (name, detail))


def _trace_files(directory):
    if not os.path.isdir(directory):
        return []
    return sorted(
        os.path.join(directory, name) for name in os.listdir(directory)
        if name.startswith("trace-") and name.endswith(".jsonl"))


def _raw_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def _snapshot(directory):
    state = {}
    for name in sorted(os.listdir(directory)):
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            continue
        state[name] = hashlib.sha256(_raw_bytes(path)).hexdigest()
    return state


# ---------------------------------------------------------------------------
# 1. 字段 / 摘要 / 脱敏反例
# ---------------------------------------------------------------------------

def t1_schema_and_redaction():
    print("[1] 记录字段与脱敏反例")
    directory = os.path.join(BASE, "t1")
    sink = TraceSink(directory, fsync=False)
    secret_args = {
        "token": "sk-live-SECRET-abc",
        "password": "hunter2",
        "path": "a.txt",
        "content": "TOP-CONTENT",
    }
    ok = sink.record(
        turn_id="turn-1", session_id="sess-1", step=1, tool="write_file",
        args=secret_args, effect="write", duration_ms=12,
        result={"ok": True, "bytes": 10}, ok=True, error_kind="")
    check("record 返回 True", ok is True)

    files = _trace_files(directory)
    check("落盘文件存在", len(files) == 1, files)
    raw = b"".join(_raw_bytes(path) for path in files)
    for needle in ("sk-live-SECRET-abc", "hunter2", "TOP-CONTENT"):
        check("原文不落盘：%s" % needle, needle.encode("utf-8") not in raw)

    read = read_trace_records(directory)
    check("读取到 1 条记录", len(read.records) == 1, read.skipped)
    record = read.records[0]
    required = (
        "turn_id", "session_id", "step", "tool", "args_digest", "effect",
        "started_at", "duration_ms", "result_digest", "ok", "error_kind",
    )
    missing = [name for name in required if name not in record]
    check("必备字段齐全", not missing, missing)
    check("schema 正确", record.get("schema") == SCHEMA, record.get("schema"))
    check("摘要为 sha256", len(str(record.get("args_digest"))) == 64,
          record.get("args_digest"))
    check("结果摘要为 sha256", len(str(record.get("result_digest"))) == 64,
          record.get("result_digest"))
    check("参数长度已记录", int(record.get("args_len") or 0) > 0,
          record.get("args_len"))
    check("敏感字段命中 >= 3", int(record.get("redacted_fields") or 0) >= 3,
          record.get("redacted_fields"))

    sink.record(turn_id="turn-2", session_id="sess-1", step=2, tool="write_file",
                args=dict(secret_args, path="b.txt"), effect="write",
                result={"ok": True}, ok=True)
    first = read_trace_records(directory).records[0]["args_digest"]
    second = read_trace_records(directory).records[1]["args_digest"]
    check("非敏感参数仍影响摘要", first != second, (first[:8], second[:8]))


# ---------------------------------------------------------------------------
# 2. 轮转不丢整条记录
# ---------------------------------------------------------------------------

def t2_rotation_keeps_whole_records():
    print("[2] 轮转不切记录")
    directory = os.path.join(BASE, "t2")
    sink = TraceSink(directory, max_file_bytes=1200, max_files=500,
                     max_total_bytes=1 << 30, fsync=False)
    for index in range(200):
        sink.record(turn_id="t-%d" % (index // 20), session_id="s",
                    step=index, tool="read_file",
                    args={"path": "f%d.txt" % index, "n": index},
                    effect="read", duration_ms=index,
                    result={"ok": True}, ok=True)
    files = _trace_files(directory)
    check("确实发生轮转", len(files) > 1, len(files))
    check("有轮转计数", sink.stats()["rotations"] >= 1,
          sink.stats()["rotations"])
    oversized = [path for path in files if os.path.getsize(path) > 1200]
    check("单文件不超上限", not oversized, oversized)
    bad_lines = []
    total = 0
    for path in files:
        with open(path, "r", encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, 1):
                text = line.strip()
                if not text:
                    continue
                total += 1
                try:
                    json.loads(text)
                except ValueError:
                    bad_lines.append((path, line_no))
    check("每行都能独立解析（无半条记录）", not bad_lines, bad_lines[:3])
    read = read_trace_records(directory)
    check("200 条记录一条不少", len(read.records) == 200 and total == 200,
          (len(read.records), total))
    check("没有坏行", read.skipped == 0, read.skipped)
    seqs = [int(item.get("seq") or 0) for item in read.records]
    check("序号连续且递增", seqs == list(range(1, 201)), seqs[:5] + seqs[-3:])


def t2b_retention():
    print("[2b] 保留份数与总字节上限")
    directory = os.path.join(BASE, "t2b")
    sink = TraceSink(directory, max_file_bytes=700, max_files=3,
                     max_total_bytes=3000, fsync=False)
    for index in range(100):
        sink.record(turn_id="t", session_id="s", step=index, tool="read_file",
                    args={"path": "f%d.txt" % index}, effect="read",
                    result={"ok": True}, ok=True)
    files = _trace_files(directory)
    total_bytes = sum(os.path.getsize(path) for path in files)
    check("文件份数不超过 max_files", len(files) <= 3, len(files))
    check("总字节不超过 max_total_bytes", total_bytes <= 3000, total_bytes)
    check("确实清理过旧文件", sink.stats()["files_pruned"] > 0,
          sink.stats()["files_pruned"])
    check("最新文件仍可读", os.path.getsize(files[-1]) > 0, files[-1])


# ---------------------------------------------------------------------------
# 3. 半行容忍
# ---------------------------------------------------------------------------

def t3_partial_tail():
    print("[3] 进程被杀留下的半行")
    directory = os.path.join(BASE, "t3")
    sink = TraceSink(directory, max_file_bytes=100000, fsync=False)
    for index in range(3):
        sink.record(turn_id="t3", session_id="s", step=index, tool="read_file",
                    args={"path": "f%d" % index}, effect="read",
                    result={"ok": True}, ok=True)
    newest = _trace_files(directory)[-1]
    fragment = b'{"schema":"xlly.trace/1","turn_id":"t-part","step":'
    with open(newest, "ab") as handle:
        handle.write(fragment)
    read = read_trace_records(directory)
    check("坏行被跳过而不是整体失败", len(read.records) == 3 and read.skipped == 1,
          (len(read.records), read.skipped))
    check("坏行有样例", bool(read.skipped_examples), read.skipped_examples)
    report = replay_trace(directory)
    check("回放也跳过坏行", report["source"]["skipped_lines"] == 1,
          report["source"]["skipped_lines"])

    sink2 = TraceSink(directory, max_file_bytes=100000, fsync=False)
    sink2.record(turn_id="after-crash", session_id="s", step=0, tool="read_file",
                 args={"path": "after"}, effect="read", result={"ok": True},
                 ok=True)
    check("重启后自动换新文件", sink2.stats()["recovered_partial_tails"] == 1,
          sink2.stats()["recovered_partial_tails"])
    read2 = read_trace_records(directory)
    check("新记录未粘在半行后", len(read2.records) == 4 and read2.skipped == 1,
          (len(read2.records), read2.skipped))


# ---------------------------------------------------------------------------
# 4. 超大单条
# ---------------------------------------------------------------------------

def t4_oversized_single_record():
    print("[4] 超大单条不撑爆文件")
    directory = os.path.join(BASE, "t4")
    sink = TraceSink(directory, max_file_bytes=4096, max_record_bytes=2048,
                     fsync=False)
    big_args = {"blob": "x" * (1024 * 1024)}
    ok = sink.record(turn_id="big", session_id="s", step=1, tool="write_file",
                     args=big_args, effect="write", result={"ok": True}, ok=True)
    check("1MB 参数仍可记录", ok is True)
    files = _trace_files(directory)
    check("文件不超过上限", all(os.path.getsize(p) <= 4096 for p in files),
          [os.path.getsize(p) for p in files])
    read = read_trace_records(directory)
    check("1MB 参数只生成一条可解析记录",
          len(read.records) == 1 and read.skipped == 0,
          (len(read.records), read.skipped))
    check("参数长度 >= 1MB", int(read.records[0].get("args_len") or 0) >= 1024 * 1024,
          read.records[0].get("args_len"))
    check("摘要仍是 64 位", len(str(read.records[0].get("args_digest"))) == 64)

    directory2 = os.path.join(BASE, "t4b")
    sink2 = TraceSink(directory2, max_file_bytes=4096, max_record_bytes=600,
                      fsync=False)
    extra = {"k%02d" % index: "v" * 120 for index in range(20)}
    sink2.record(turn_id="extra", session_id="s", step=2, tool="read_file",
                 args={"path": "a"}, effect="read", result={"ok": True},
                 ok=True, extra=extra)
    lines = []
    for path in _trace_files(directory2):
        with open(path, "r", encoding="utf-8") as handle:
            lines.extend(line.strip() for line in handle if line.strip())
    check("超长记录被截断为单行", len(lines) == 1, len(lines))
    record = json.loads(lines[0])
    check("记录带 truncated 标记", record.get("truncated") is True,
          record.get("truncated"))
    check("超长单行不超过 max_record_bytes", len(lines[0].encode("utf-8")) <= 600,
          len(lines[0].encode("utf-8")))


# ---------------------------------------------------------------------------
# 5. 写失败不拖垮主流程
# ---------------------------------------------------------------------------

def t5_write_failure_is_sideband():
    print("[5] 写失败只计数不抛异常")
    blocker = os.path.join(BASE, "t5-not-a-dir")
    with open(blocker, "w", encoding="utf-8") as handle:
        handle.write("x")
    messages = []
    sink = TraceSink(blocker, log_hook=messages.append, fsync=False)
    results = [sink.record(turn_id="t5", session_id="s", step=index,
                           tool="read_file", args={"path": "a"},
                           effect="read", ok=True) for index in range(3)]
    check("record 返回 False 而不抛异常", results == [False, False, False], results)
    stats = sink.stats()
    check("失败次数被计数", stats["write_failures"] == 3, stats["write_failures"])
    health = sink.health()
    check("health 标记不健康", health["ok"] is False, health)
    check("health 带 i18n key", health["message_key"] == MSG_TRACE_WRITE_FAILED,
          health["message_key"])
    check("日志钩子可见 write failed", len(messages) >= 3
          and "write failed" in messages[-1], messages[-1:])
    check("last_error 已记录", bool(stats["last_error"]), stats["last_error"])


# ---------------------------------------------------------------------------
# 6. 回放报告
# ---------------------------------------------------------------------------

def t6_replay_report():
    print("[6] 回放报告")
    directory = os.path.join(BASE, "t6")
    sink = TraceSink(directory, fsync=False)
    rows = [
        ("turn-a", "sess-1", 1, "read_file", 10, True, "", 1000.0),
        ("turn-a", "sess-1", 2, "write_file", 30, True, "", 1001.0),
        ("turn-a", "sess-1", 3, "run_shell", 100, False, "timeout", 1002.0),
        ("turn-b", "sess-2", 1, "read_file", 5, True, "", 2000.0),
        ("turn-b", "sess-2", 2, "http_get", 20, False, "permission", 2001.0),
    ]
    for turn_id, session_id, step, tool, duration, ok, error_kind, started in rows:
        sink.record(turn_id=turn_id, session_id=session_id, step=step,
                    tool=tool, args={"k": step}, effect="unknown",
                    started_at=started, duration_ms=duration,
                    result={"ok": ok}, ok=ok, error_kind=error_kind)
    report = replay_trace(directory)
    check("步数 5", report["steps"] == 5, report["steps"])
    check("轮数 2", len(report["turns"]) == 2, len(report["turns"]))
    check("会话 2", len(report["sessions"]) == 2, report["sessions"])
    first = report["turns"][0]
    check("第一轮按时间排序", first["turn_id"] == "turn-a", first["turn_id"])
    check("第一轮有 1 个失败步", first["failed_steps"] == 1, first["failed_steps"])
    check("第一轮耗时 140ms", first["total_ms"] == 140, first["total_ms"])
    tools = report["tools"]
    check("read_file 调用 2 次", tools["read_file"]["calls"] == 2,
          tools["read_file"])
    check("run_shell 失败 1 次", tools["run_shell"]["errors"] == 1,
          tools["run_shell"])
    check("失败按错误类型归集",
          report["failures"]["by_error_kind"].get("timeout") == 1
          and report["failures"]["by_error_kind"].get("permission") == 1,
          report["failures"]["by_error_kind"])
    check("失败按工具归集",
          report["failures"]["by_tool"].get("run_shell") == 1
          and report["failures"]["by_tool"].get("http_get") == 1,
          report["failures"]["by_tool"])
    check("最差轮次有 2 条", len(report["failures"]["worst_turns"]) == 2,
          report["failures"]["worst_turns"])
    duration = report["duration"]
    check("总耗时 165ms", duration["total_ms"] == 165, duration["total_ms"])
    check("最大耗时 100ms", duration["max_ms"] == 100, duration["max_ms"])
    check("耗时桶正确",
          duration["buckets_ms"] == {"<10": 1, "10-100": 3,
                                     "100-1000": 1, ">=1000": 0},
          duration["buckets_ms"])
    check("分位数有序",
          duration["p50_ms"] <= duration["p90_ms"] <= duration["p95_ms"]
          <= duration["max_ms"], duration)
    rendered = render_trace_report(report)
    for token in ("read_file", "run_shell", "timeout", "failures"):
        check("报告含 %s" % token, token in rendered)
    localized = render_trace_report(report, labels={"title": "TRACE-ZH"})
    check("标签可注入译文", localized.startswith("TRACE-ZH"), localized[:20])
    check("i18n key 表完整",
          set(LABEL_I18N_KEYS) == {"title", "source", "turns", "tools",
                                   "duration", "failures", "empty", "skipped"},
          sorted(LABEL_I18N_KEYS))


# ---------------------------------------------------------------------------
# 7. 回放只读
# ---------------------------------------------------------------------------

def t7_replay_is_read_only():
    print("[7] 回放前后目录哈希不变")
    directory = os.path.join(BASE, "t7")
    sink = TraceSink(directory, fsync=False)
    for index in range(5):
        sink.record(turn_id="t7", session_id="s", step=index, tool="read_file",
                    args={"path": "f%d" % index}, effect="read",
                    result={"ok": True}, ok=True)
    with open(os.path.join(directory, "sentinel.txt"), "w", encoding="utf-8") as handle:
        handle.write("do-not-touch")
    before = _snapshot(directory)
    replay_trace(directory)
    render_trace_report(replay_trace(directory))
    read_trace_records(directory)
    after = _snapshot(directory)
    check("回放未改动任何文件", before == after, (before, after))
    check("回放未新建文件", set(before) == set(after),
          (set(before) ^ set(after)))
    missing = os.path.join(BASE, "t7-missing")
    read = read_trace_records(missing)
    check("缺失路径返回 exists=False", read.exists is False and not read.records,
          read.exists)
    check("缺失路径未被创建", not os.path.exists(missing), missing)


# ---------------------------------------------------------------------------
# 8. event_bus 订阅（必须 async）
# ---------------------------------------------------------------------------

def t8_event_bus_subscriber():
    print("[8] event_bus 异步订阅")
    directory = os.path.join(BASE, "t8")
    sink = TraceSink(directory, fsync=False)
    subscriber = TraceEventSubscriber(sink, default_turn_id="turn-default")
    check("订阅端是 async",
          inspect.iscoroutinefunction(subscriber.__call__), subscriber.__call__)

    async def scenario():
        bus = EventBus()
        bus.subscribe("tool_call", subscriber)
        event = ToolCallEvent(
            session_id="sess-ev", task_id="task-ev",
            payload={"tool": "read_file", "args": {"path": "a.txt",
                                                   "token": "SECRET-EV"},
                     "ok": True, "result": {"n": 3}, "duration_ms": 7,
                     "effect": "read", "step": 2, "turn_id": "turn-ev"})
        await bus.publish(event)
        drained = await bus.drain(3.0)
        stats = bus.stats()
        await bus.aclose()
        return drained, stats

    drained, stats = __import__("asyncio").run(scenario())
    check("总线完成消费", drained is True, drained)
    check("总线无 handler 错误", stats["handler_errors"] == 0,
          stats["handler_errors"])
    check("总线识别为 async 订阅",
          bool(stats["subscriptions"]) and stats["subscriptions"][0]["is_async"] is True,
          stats["subscriptions"])
    deadline = time.time() + 3.0
    while time.time() < deadline and sink.stats()["records_written"] < 1:
        time.sleep(0.02)
    read = read_trace_records(directory)
    check("事件生成了 1 条 trace", len(read.records) == 1, len(read.records))
    if read.records:
        record = read.records[0]
        check("tool 字段正确", record.get("tool") == "read_file", record.get("tool"))
        check("turn 字段正确", record.get("turn_id") == "turn-ev", record.get("turn_id"))
        check("session 字段正确", record.get("session_id") == "sess-ev",
              record.get("session_id"))
        check("耗时字段正确", record.get("duration_ms") == 7, record.get("duration_ms"))
        check("step 字段正确", record.get("step") == 2, record.get("step"))
    raw = b"".join(_raw_bytes(path) for path in _trace_files(directory))
    check("事件里的敏感原文不落盘", b"SECRET-EV" not in raw)


# ---------------------------------------------------------------------------
# 9. 静态自检
# ---------------------------------------------------------------------------

def t9_static_selfcheck():
    print("[9] 纯标准库 / 无平台特判 / 无 print")
    path = os.path.join(ROOT, "xlly_harness", "core", "trace.py")
    with open(path, "r", encoding="utf-8") as handle:
        source = handle.read()
    for needle in ("os.name", "sys.platform", "platform.system"):
        check("无平台特判：%s" % needle, needle not in source)
    check("库内无 print", "print(" not in source)
    tree = ast.parse(source)
    allowed = {"__future__", "asyncio", "functools", "hashlib", "json", "math",
               "os", "re", "threading", "dataclasses", "datetime", "typing"}
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    check("仅标准库导入", found <= allowed, sorted(found - allowed))
    exported = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "__all__"
                for target in node.targets):
            exported = {item.value for item in node.value.elts
                        if isinstance(item, ast.Constant)}
    for name in ("TraceSink", "TraceEventSubscriber", "read_trace_records",
                 "replay_trace", "render_trace_report", "MSG_TRACE_WRITE_FAILED"):
        check("导出 %s" % name, name in exported)


# ---------------------------------------------------------------------------
# 10. 并发追加不产生半行
# ---------------------------------------------------------------------------

def t10_concurrent_append():
    print("[10] 并发追加")
    directory = os.path.join(BASE, "t10")
    sink = TraceSink(directory, max_file_bytes=4096, max_files=200,
                     max_total_bytes=1 << 30, fsync=False)

    def worker(worker_id):
        for index in range(40):
            sink.record(turn_id="w%d" % worker_id, session_id="s",
                        step=index, tool="read_file",
                        args={"path": "w%d-%d" % (worker_id, index)},
                        effect="read", result={"ok": True}, ok=True)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    read = read_trace_records(directory)
    check("320 条全部可解析", len(read.records) == 320 and read.skipped == 0,
          (len(read.records), read.skipped))


def main():
    print("=" * 60)
    print("R136.83 本地结构化 trace 落盘与回放自测")
    print("临时目录：%s" % BASE)
    print("=" * 60)
    for case in (t1_schema_and_redaction, t2_rotation_keeps_whole_records,
                 t2b_retention, t3_partial_tail, t4_oversized_single_record,
                 t5_write_failure_is_sideband, t6_replay_report,
                 t7_replay_is_read_only, t8_event_bus_subscriber,
                 t9_static_selfcheck, t10_concurrent_append):
        try:
            case()
        except Exception as exc:  # 单例失败不阻断其余用例
            FAILS.append({"name": case.__name__, "detail": repr(exc)})
            print("  [!!] %s 抛出异常：%r" % (case.__name__, exc))
    print("=" * 60)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), FAILS))
        print("临时目录已保留：%s" % BASE)
        return 1
    print("全部通过")
    shutil.rmtree(BASE, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
