# -*- coding: utf-8 -*-
"""上下文预算与工具输出压缩（R136.77）离线回归。

说明（文件名）
--------------
任务书指定 `tests/context_budget_test.py`，但该文件**已被既有套件占用**
（`agent/context.py` 的「41k 就满」口径回归，提交 1167542）。覆盖它会删掉
既有判据，故本套件命名为 `context_budget_trim_test.py`，偏离原因登记在
`2026-11-09/context-budget/outputs/REGISTRATION.md`。

钉住三件可证伪的事
------------------
1. 5000 行日志中间埋 1 行 Traceback + 1 个文件路径 → 裁剪后两项必须仍在，
   且省略标记写明「此处省略 N 行」，句柄回读逐字节一致；
2. 200KB 压缩成一行的 JSON → 摘要本身仍是**合法 JSON**，不是被切坏的片段；
   非 JSON 超长单行 → 显式标注「按字符边界截断、未做结构解析」，并保留
   省略区内的关键线索片段；
3. 句柄文件被删 → `HandleMissing`；被改写 → `HandleCorrupt`；绝不返回空串。

另：6 类真实形态的前后字节 / token 对照、turn_budget 预算口径未被改动。
"""
import json
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-contextbudget-")
os.environ.pop("XLLY_TRIM_BYTES", None)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.agent import context_budget as CB  # noqa: E402
from xlly_harness.agent import turn_budget as TB  # noqa: E402
from xlly_harness.tools import output_trim as T  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ── 六类真实形态输入 ─────────────────────────────────────────
def build_log(lines=5000):
    out = []
    for i in range(lines):
        out.append("2026-11-09T10:%02d:%02d INFO svc=worker step=%04d "
                   "status=ok elapsed=%dms" % (i // 60 % 60, i % 60, i, i % 97))
    out[lines // 2] = "Traceback (most recent call last):"
    if lines // 2 + 2 < lines:
        out[lines // 2 + 1] = '  File "/srv/app/worker.py", line 88, in handle'
        out[lines // 2 + 2] = "ValueError: bad payload"
    out[max(0, lines - 1000)] = (
        "2026-11-09T11:00:00 ERROR retry exhausted exit code 1")
    return "\n".join(out)


def build_diff(files=40, hunks=2, body=30):
    out = []
    for f in range(files):
        out += ["diff --git a/src/mod%02d.py b/src/mod%02d.py" % (f, f),
                "index %07d..%07d 100644" % (f, f + 1),
                "--- a/src/mod%02d.py" % f,
                "+++ b/src/mod%02d.py" % f]
        for h in range(hunks):
            out.append("@@ -%d,%d +%d,%d @@" % (h * body + 1, body,
                                                h * body + 1, body + 2))
            for k in range(body):
                if k % 7 == 0:
                    out.append("-old_line_%d_%d" % (f, k))
                else:
                    out.append("+new_line_%d_%d" % (f, k))
    return "\n".join(out)


def build_table(rows=2000, cols=30, preamble=50):
    header = ["id", "name"] + ["c%d" % i for i in range(cols - 2)]
    out = ["fetching rows %d ..." % i for i in range(preamble)]
    out.append("\t".join(header))
    for r in range(rows):
        vals = [str(r), "user%d" % r] + [str((r * i) % 1000)
                                         for i in range(2, cols)]
        if r == rows // 2:
            vals[3] = "ERROR"
        out.append("\t".join(vals))
    return "\n".join(out)


def build_deep_json(records=600):
    obj = {
        "service": "billing", "version": "9.0",
        "meta": {"region": "cn", "nested": {"a": {"b": {"c": {
            "d": {"error": "upstream timeout"}}}}}},
        "items": [],
    }
    for i in range(records):
        obj["items"].append({
            "id": i,
            "user": {"profile": {"name": "u%d" % i, "tags": ["a", "b"],
                                 "extra": {"score": i % 100}}},
            "status": "ok",
        })
    return json.dumps(obj, ensure_ascii=False, indent=2)


def build_binary():
    raw = bytes(range(256)) * 800
    return raw.decode("latin-1")


def build_ultra_json(n=3000):
    arr = [{"id": i, "name": "item-%d" % i, "price": i * 1.5,
            "tags": ["a", "b", "c"], "meta": {"idx": i, "ok": True}}
           for i in range(n)]
    return json.dumps(arr, ensure_ascii=False, separators=(",", ":"))


# ── 用例 ─────────────────────────────────────────────────────
def t1_classify():
    print("[1] 形态识别")
    check("长日志 → log", T.classify(build_log(200), "run_shell") == "log")
    check("大 diff → diff", T.classify(build_diff(3), "git_diff") == "diff")
    check("宽表格 → table", T.classify(build_table(20, 8, 0), "data_query") == "table")
    check("深 JSON → json", T.classify(build_deep_json(5), "web_fetch") == "json")
    check("二进制误读 → binary", T.classify(build_binary(), "read_file") == "binary")
    check("超长单行 JSON → json",
          T.classify(build_ultra_json(40), "read_file") == "json")


def t2_log_counterexample():
    print("[2] 反例一：5000 行日志里的 Traceback 与文件路径必须仍在")
    src = build_log()
    res = T.trim(src, tool_name="run_shell")
    check("已裁剪", res.trimmed)
    check("Traceback 仍在", "Traceback" in res.text)
    check("文件路径仍在", "/srv/app/worker.py" in res.text)
    check("行号仍在", "line 88" in res.text)
    check("退出码仍在", "exit code 1" in res.text)
    check("省略标记写明行数", "此处省略" in res.text and "行" in res.text)
    check("省略行数 > 0", res.omitted_lines > 0, res.omitted_lines)
    check("事实计数：traceback ≥ 1", res.facts["kept"].get("traceback", 0) >= 1)
    check("事实计数：file ≥ 1", res.facts["kept"].get("file", 0) >= 1)
    check("事实计数：exit ≥ 1", res.facts["kept"].get("exit", 0) >= 1)
    check("回读逐字节一致", T.read_handle(res.handle) == src)
    print("      原始 %d B → 保留 %d B，省略 %d 行"
          % (res.original_bytes, res.kept_bytes, res.omitted_lines))


def t3_long_json_counterexample():
    print("[3] 反例二-A：200KB 单行 JSON 不能被切成无效片段")
    src = build_ultra_json()
    res = T.trim(src, tool_name="read_file")
    check("识别为 json", res.kind == "json", res.kind)
    check("已裁剪", res.trimmed)
    ok_json = False
    try:
        obj = json.loads(res.text)
        ok_json = obj.get("_trimmed") is True and obj.get("_kind") == "json"
    except Exception as e:                                       # noqa: BLE001
        print("      JSON 解析失败：%s" % e)
    check("摘要本身是合法 JSON 且带 _trimmed 标记", ok_json)
    check("摘要保留原始字节数", json.loads(res.text).get("_original_bytes")
          == res.original_bytes)
    check("回读逐字节一致", T.read_handle(res.handle) == src)
    print("      原始 %d B → 摘要 %d B"
          % (res.original_bytes, res.kept_bytes))


def t4_long_text_counterexample():
    print("[4] 反例二-B：非 JSON 超长单行不得冒充完整原文")
    src = ("A" * 100000
           + " ERROR /opt/app/service.py:12 failed exit code 7 "
           + "B" * 100000)
    res = T.trim(src, tool_name="run_shell")
    check("已裁剪", res.trimmed)
    check("显式标注按字符边界截断", "按字符边界截断" in res.text)
    check("显式标注未做结构解析", "未做结构解析" in res.text)
    check("写明此处省略字符数", "此处省略" in res.text)
    check("省略区内的错误仍在", "ERROR" in res.text)
    check("省略区内的路径仍在", "/opt/app/service.py" in res.text)
    check("省略区内的退出码仍在", "exit code 7" in res.text)
    check("回读逐字节一致", T.read_handle(res.handle) == src)
    print("      原始 %d B → 保留 %d B"
          % (res.original_bytes, res.kept_bytes))


def t5_handle_failures():
    print("[5] 反例三：句柄失效必须显式报错")
    base = tempfile.mkdtemp(prefix="xlly-cb-handle-")
    text = "原文 payload\n第二行\n"
    h = T.save_handle(text, base_dir=base)
    check("句柄格式合法", h.startswith("trim-") and len(h) == 21, h)
    check("正常回读一致", T.read_handle(h, base_dir=base) == text)
    os.remove(T.handle_path(h, base_dir=base))
    got = ""
    try:
        got = T.read_handle(h, base_dir=base)
    except T.HandleMissing as e:
        got = "<HandleMissing>"
        check("缺失时异常含句柄名", h in str(e))
    except Exception as e:                                       # noqa: BLE001
        got = "<其他异常:%s>" % type(e).__name__
    check("文件被删 → HandleMissing（不返回空串）", got == "<HandleMissing>", got)

    h2 = T.save_handle("tamper me", base_dir=base)
    with open(T.handle_path(h2, base_dir=base), "wb") as f:
        f.write(b"different bytes")
    got2 = ""
    try:
        got2 = T.read_handle(h2, base_dir=base)
    except T.HandleCorrupt:
        got2 = "<HandleCorrupt>"
    except Exception as e:                                       # noqa: BLE001
        got2 = "<其他异常:%s>" % type(e).__name__
    check("内容被改写 → HandleCorrupt", got2 == "<HandleCorrupt>", got2)

    bad = ""
    try:
        T.handle_path("../../etc/passwd")
    except T.TrimError:
        bad = "ok"
    check("非法句柄拒绝拼接路径", bad == "ok", bad)


def t6_diff_and_table():
    print("[6] 分级策略：diff 结构锚点 / 表头 / 错误行")
    dsrc = build_diff()
    dres = T.trim(dsrc, tool_name="git_diff")
    check("diff 已裁剪", dres.trimmed)
    check("中间文件的 diff 头仍在", "diff --git a/src/mod20.py" in dres.text)
    check("hunk 头 @@ 仍在", "@@" in dres.text)
    check("+++ 文件行仍在", "+++ b/src/mod20.py" in dres.text)
    check("diff 回读一致", T.read_handle(dres.handle) == dsrc)

    tsrc = build_table()
    tres = T.trim(tsrc, tool_name="data_query")
    check("table 已裁剪", tres.trimmed)
    check("表头仍在（位于中间区）", "id\tname" in tres.text)
    check("中间的错误行仍在", "ERROR" in tres.text)
    check("table 回读一致", T.read_handle(tres.handle) == tsrc)


def t7_misc():
    print("[7] 阈值 / 二进制 / 深 JSON / 接入层")
    small = "hello\nworld\n"
    r = T.trim(small, tool_name="run_shell")
    check("低于阈值不裁剪", not r.trimmed and r.text == small)
    check("低于阈值不产生句柄", r.handle == "")

    bsrc = build_binary()
    bres = T.trim(bsrc, tool_name="read_file")
    check("二进制识别", bres.kind == "binary")
    check("二进制给出 sha256", "sha256=" in bres.text)
    check("二进制回读一致", T.read_handle(bres.handle) == bsrc)

    jsrc = build_deep_json()
    jres = T.trim(jsrc, tool_name="web_fetch")
    check("深 JSON 已裁剪", jres.trimmed)
    check("深 JSON 的错误键行仍在", '"error"' in jres.text)
    check("深 JSON 回读一致", T.read_handle(jres.handle) == jsrc)

    CB.reset_stats()
    out = CB.compress_tool_result("run_shell", build_log())
    check("接入层返回字符串且变短", isinstance(out, str) and len(out) < len(build_log()))

    class Boom(object):
        def __str__(self):
            raise RuntimeError("boom")

    fo = CB.compress_tool_result("run_shell", Boom())
    check("失败 fail-soft 不抛异常", isinstance(fo, str))
    check("失败计入统计", CB.snapshot()["failed"] >= 1)

    items = [("c1", "run_shell", {}, build_log()), ("bad-item",)]
    got = CB.compress_results(items)
    check("批量压缩等长", len(got) == 2)
    check("非四元组原样保留", got[1] == ("bad-item",))
    check("四元组结果已压缩", len(got[0][3]) < len(build_log()))


def t8_quantification():
    print("[8] 六类真实形态量化对照")
    samples = [
        {"name": "长日志 5000 行", "tool": "run_shell", "text": build_log()},
        {"name": "大 diff 40 文件", "tool": "git_diff", "text": build_diff()},
        {"name": "宽表格 2000x30", "tool": "data_query", "text": build_table()},
        {"name": "深 JSON 600 项", "tool": "web_fetch", "text": build_deep_json()},
        {"name": "二进制误读 200KB", "tool": "read_file", "text": build_binary()},
        {"name": "超长单行 JSON 200KB", "tool": "read_file", "text": build_ultra_json()},
    ]
    report = CB.measure(samples)
    print()
    print(CB.render_markdown(report))
    print()
    rows = report["rows"]
    check("六个样本都已量化", len(rows) == 6, len(rows))
    check("每个样本都变小", all(r["kept_bytes"] < r["original_bytes"] for r in rows),
          [(r["name"], r["kept_bytes"], r["original_bytes"]) for r in rows])
    check("总体节省 ≥ 60%", report["totals"]["saved_ratio"] >= 0.60,
          report["totals"])
    check("token 估算前后对照可用",
          report["totals"]["kept_tokens"] < report["totals"]["original_tokens"])
    kinds = set(r["kind"] for r in rows)
    check("覆盖 log/diff/table/json/binary",
          {"log", "diff", "table", "json", "binary"} <= kinds, kinds)


def t9_turn_budget_untouched():
    print("[9] turn_budget 预算口径未被改动")
    check("默认输出上限仍是 4 MiB",
          TB.DEFAULT_OUTPUT_BYTES == 4 * 1024 * 1024, TB.DEFAULT_OUTPUT_BYTES)
    lim = TB.resolve_limits()
    check("预算解析仍返回正数", int(lim.get("output_bytes") or 0) > 0, lim)
    check("本模块不写 turn_budget 常量",
          not hasattr(CB, "DEFAULT_OUTPUT_BYTES"))


def main():
    print("[*] 上下文预算与工具输出压缩（R136.77，离线）")
    t1_classify()
    t2_log_counterexample()
    t3_long_json_counterexample()
    t4_long_text_counterexample()
    t5_handle_failures()
    t6_diff_and_table()
    t7_misc()
    t8_quantification()
    t9_turn_budget_untouched()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("上下文预算与工具输出压缩测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
