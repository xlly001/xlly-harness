# -*- coding: utf-8 -*-
"""port 双机验证：同一组只读检查在两端各跑一遍、比对、如实报差异。

[2026-10-11 新增] 钉死的东西：
  1. 检查是 **argv 列表**（不是 shell 字符串）—— 两端各自执行，避免 shell 差异混进比对；
  2. 远端执行器可注入（测试用）或由 `ARCH_PORT_REMOTE_CMD` 模板生成（{cmd} 占位）；
  3. 比对前归一（CRLF/行尾空白/首尾空行），差异给出"第一处不同"的可读定位；
  4. **没配检查 / 没配远端 -> 明确 skipped 并写原因**，绝不假装比对过；
  5. 双机段由**代码**补进产出（与平台矩阵同一手法），diff 时逐条列出。

运行：python tests/arch_port_multi_test.py
"""
import atexit
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"
from _arch_fakes import FakeLoop  # noqa: E402

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_port_multi_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness import config  # noqa: E402
from xlly_harness.arch import ArchContext, run_arch  # noqa: E402
import shlex  # noqa: E402

from xlly_harness.arch.port import (  # noqa: E402
    build_remote_argv, compare_check, multi_block, normalize_output, remote_runner,
    run_local_check, run_multi_checks, sh_quote_script,
)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


PY = sys.executable
TMP = tempfile.mkdtemp(prefix="port-multi-")


class FakeRunner:
    """可编程的假子 agent（port 会用它跑 planner/summarizer）。"""

    def __init__(self, plan=None, report="结论：本机已完成。"):
        self.plan = plan or ('{"steps":[{"step":"读文件确认端口","platforms":[],'
                             '"branch":"","verify":"看配置"}]}')
        self.report = report
        self.calls = []

    def __call__(self, spec):
        self.calls.append(spec)
        role = str(spec.get("role") or "")
        sink = spec.get("_usage_sink")
        if isinstance(sink, dict):
            sink.update({"prompt": 200, "completion": 80, "total": 280, "calls": 1,
                         "source": "mock"})
        return spec.get("id", ""), (self.plan if role == "planner" else self.report)


WIN = {"platform": "win", "family": "win", "has_bash": False, "known_limits": []}


def t1_normalize():
    print("\n[T1] 归一：CRLF/CR、行尾空白、首尾空行")
    check("CRLF -> LF", normalize_output("a\r\nb") == "a\nb")
    check("裸 CR -> LF", normalize_output("a\rb") == "a\nb")
    check("逐行去尾空白", normalize_output("a   \nb\t\n") == "a\nb")
    check("去首尾空行", normalize_output("\n\n a \n\n") == " a")
    check("空输入", normalize_output(None) == "" and normalize_output("") == "")


def t2_local():
    print("\n[T2] 本机执行：真跑、命令不存在、超时都不抛")
    r = run_local_check([PY, "-V"])
    check("正常命令 rc=0 且有输出", r["rc"] == 0 and r["stdout"].strip(), r)
    r2 = run_local_check([PY, "-c", "raise SystemExit(3)"])
    check("非零 rc 如实带出", r2["rc"] == 3, r2["rc"])
    r3 = run_local_check(["这个命令不存在-xyz"])
    check("命令不存在 -> error 字段（不抛）", bool(r3["error"]), r3)
    r4 = run_local_check([PY, "-c", "import time; time.sleep(3)"], timeout=1)
    check("超时 -> error=超时", r4["error"] == "超时", r4)


def t3_remote_runner():
    print("\n[T3] 远端执行器：没配就明说；注入可用；模板 {cmd} 替换正确")
    runner, why = remote_runner(ArchContext())
    check("没配置 -> (None, 原因)", runner is None and "没有远端执行器" in why, why)

    calls = []

    def inj(argv):
        calls.append(list(argv))
        return {"rc": 0, "stdout": "remote-ok", "stderr": ""}

    ctx = ArchContext(data={"remote_runner": inj})
    r, w = remote_runner(ctx)
    check("注入型可用并注明来源", callable(r) and "注入" in w, w)
    got = r(["echo", "hi"])
    check("argv 原样传给注入器", calls[-1] == ["echo", "hi"] and got["rc"] == 0, (calls, got))

    script = os.path.join(TMP, "fake_remote.py")
    with io.open(script, "w", encoding="utf-8") as f:
        f.write("import sys\nprint('REMOTE:' + ' '.join(sys.argv[1:]))\n")
    check("数组模板：逐元素替换 {cmd}",
          build_remote_argv('["adb","shell","run-as","com.termux","sh","-c","{cmd}"]',
                            ["uname", "-s"]) == ["adb", "shell", "run-as", "com.termux",
                                                 "sh", "-c", "uname -s"],
          build_remote_argv('["a","{cmd}"]', ["x", "y"]))
    check("字符串模板：文本替换后整体拆词（{cmd} 不保证单 token）",
          build_remote_argv("echo {cmd}", ["a", "b"]) == ["echo", "a", "b"],
          build_remote_argv("echo {cmd}", ["a", "b"]))
    check("数组模板：{cmd} 放在一个 argv 元素里，参数已各自加引号",
          build_remote_argv('["sh","-c","{cmd}"]', ["echo", "a b"]) == ["sh", "-c", "echo 'a b'"],
          build_remote_argv('["sh","-c","{cmd}"]', ["echo", "a b"]))
    check("坏模板不抛", isinstance(build_remote_argv("[不是 json", ["a"]), list))
    # [2026-10-11 真机演练暴露] adb/ssh 会把 argv 拼成一条命令、再交给对端壳解析一层：
    # 只给参数加引号不够，必须用 {cmd_shq} 把整段脚本再转义一层。
    check("sh_quote_script 转义内部单引号",
          sh_quote_script("echo it's ok") == "'echo it'\\''s ok'", sh_quote_script("echo it's ok"))
    el = build_remote_argv('["adb","shell","run-as","com.termux","sh","-c","{cmd_shq}"]',
                           ["python", "-c", "import sys;print(sys.platform)"],
                           prelude="export PATH=/p;")[-1]
    check("adb 模板：{cmd_shq} 落成单个 argv 元素", el.startswith("'") and el.endswith("'"), el)
    check("外层壳解析后恰好得到原脚本",
          shlex.split(el) == ["export PATH=/p; python -c 'import sys;print(sys.platform)'"],
          shlex.split(el))
    check("参数里的分号没被外层壳当语句分隔（仍在引号内）",
          ";" in shlex.split(el)[0] and shlex.split(el)[0].count("'") == 2, shlex.split(el)[0])
    check("{cmd} 与 {cmd_shq} 语义不同",
          build_remote_argv('["{cmd}"]', ["a", "b"])[0] == "a b"
          and build_remote_argv('["{cmd_shq}"]', ["a", "b"])[0] == "'a b'",
          (build_remote_argv('["{cmd}"]', ["a", "b"]),
           build_remote_argv('["{cmd_shq}"]', ["a", "b"])))
    check("prelude 属于远端环境：{cmd} 也带上",
          build_remote_argv('["{cmd}"]', ["a"], prelude="export X=1;")[0] == "export X=1; a",
          build_remote_argv('["{cmd}"]', ["a"], prelude="export X=1;")[0])
    # 平台无关断言：POSIX 下 shlex 会把引号去掉、Windows 下保留 —— 只断言
    # "脚本仍是一个 token"（这正是外层壳需要保证的），别绑死引号字符。
    _got = build_remote_argv("sh -c {cmd_shq}", ["a", "b"])
    check("字符串模板也支持 {cmd_shq}（脚本仍是单个 token）",
          _got[:2] == ["sh", "-c"] and _got[-1].strip("'") == "a b", _got)

    old = getattr(config, "ARCH_PORT_REMOTE_CMD", "")
    try:
        import json as _json
        config.ARCH_PORT_REMOTE_CMD = _json.dumps([PY, script, "{cmd}"])
        r2, w2 = remote_runner(ArchContext())
        check("模板型可用并注明来源", callable(r2) and "模板" in w2, w2)
        out = r2(["echo", "hi"])
        check("数组模板真跑：argv 原样到达远端", "REMOTE:echo hi" in out["stdout"], out)
        config.ARCH_PORT_REMOTE_CMD = _json.dumps([PY, script + ".nope", "{cmd}"])
        out2 = remote_runner(ArchContext())[0](["echo", "hi"])
        check("远端出错 -> error/非零 rc（不抛）",
              bool(out2.get("error")) or out2.get("rc") not in (0, None), out2)
    finally:
        config.ARCH_PORT_REMOTE_CMD = old


def t4_compare():
    print("\n[T4] 比对：一致 / 差异（输出、退出码）/ 出错 / 归一后一致")
    same = compare_check([PY, "-V"], {"rc": 0, "stdout": "3.14\n"}, {"rc": 0, "stdout": "3.14"})
    check("输出一致 -> same", same["status"] == "same", same)
    crlf = compare_check(["x"], {"rc": 0, "stdout": "a\r\nb  \n"}, {"rc": 0, "stdout": "a\nb\n"})
    check("归一后一致 -> same", crlf["status"] == "same", crlf)
    d1 = compare_check(["x"], {"rc": 0, "stdout": "1"}, {"rc": 0, "stdout": "2"})
    check("输出不同 -> diff 且定位到行", d1["status"] == "diff" and "第 1 行" in d1["detail"], d1)
    d2 = compare_check(["x"], {"rc": 0, "stdout": "s"}, {"rc": 2, "stdout": "s"})
    check("退出码不同 -> diff 并写明", d2["status"] == "diff" and "退出码" in d2["detail"], d2)
    e = compare_check(["x"], {"error": "命令不存在"}, {"rc": 0, "stdout": ""})
    check("任一端出错 -> error", e["status"] == "error", e)


def t5_multi():
    print("\n[T5] 汇总：计数、顺序、空检查、无远端")
    ok = lambda argv: dict(run_local_check(argv))
    bad = lambda argv: dict(run_local_check(argv), stdout="不同")
    r = run_multi_checks([[PY, "-V"], [PY, "-c", "print(1)"]], ok)
    check("全一致计数", (r["enabled"], r["same"], r["diff"]) == (True, 2, 0), r["reason"])
    check("逐条有明细", len(r["rows"]) == 2 and all(x["status"] == "same" for x in r["rows"]))
    r2 = run_multi_checks([[PY, "-c", "print(1)"]], bad)
    check("有差异计数", (r2["same"], r2["diff"]) == (0, 1), r2["reason"])
    check("空检查 -> 不启用并给原因",
          run_multi_checks([], ok)["enabled"] is False
          and "没配双机检查" in run_multi_checks([], ok)["reason"])
    check("无远端 -> 不启用并给原因",
          run_multi_checks([[PY, "-V"]], None)["enabled"] is False
          and "没有远端" in run_multi_checks([[PY, "-V"]], None)["reason"])
    check("段里带未执行原因", "未执行" in multi_block(run_multi_checks([], ok)))


def _run_port(multi_checks, remote=None, report="结论：本机已完成。"):
    runner = FakeRunner(report=report)
    ctx = ArchContext(goal="确认端口", history=[], runner=runner,
                      loop_runner=FakeLoop("产出内容" * 20),
                      data={"profile": WIN, "max_steps": 1})
    if multi_checks is not None:
        ctx.data["checks"] = multi_checks
    if remote is not None:
        ctx.data["remote_runner"] = remote
    return run_arch("port", "确认端口", ctx=ctx)


def t6_integration():
    print("\n[T6] 集成：注入检查 + 假远端 -> 证据/阶段/产出都对")
    ok = lambda argv: dict(run_local_check(argv))
    res = _run_port([[PY, "-V"]], remote=ok)
    ev = res["evidence"]
    mc = ev.get("multi_check") or {}
    check("evidence 里有 multi_check", isinstance(mc, dict) and mc.get("checks") == 1, mc)
    check("计数正确（1 项一致）", mc.get("same") == 1 and mc.get("enabled") is True, mc)
    check("阶段里有 MULTI 且是 done",
          any(s["title"].startswith("MULTI") and s["status"] == "done" for s in res["steps"]),
          [s["title"] for s in res["steps"]])
    check("产出里有【双机比对】段", "【双机比对" in res["output"], res["output"][-160:])
    check("code_gates 带上 run_multi_checks",
          "run_multi_checks" in (ev.get("code_gates") or []), ev.get("code_gates"))

    bad = lambda argv: dict(run_local_check(argv), stdout="远端不一样")
    res2 = _run_port([[PY, "-c", "print(7)"]], remote=bad)
    mc2 = res2["evidence"].get("multi_check") or {}
    check("有差异时如实计数", mc2.get("diff") == 1, mc2)
    check("差异明细写进产出（模型漏写也在）", "有差异" in res2["output"], res2["output"][-220:])


def t7_not_configured():
    print("\n[T7] 没配检查/远端：skipped + 原因，绝不假装比对过")
    res = _run_port(None, remote=None)
    st = [s for s in res["steps"] if s["title"].startswith("MULTI")]
    check("MULTI 阶段存在且为 skipped", st and st[0]["status"] == "skipped",
          st[0] if st else None)
    check("skipped 原因写明缺什么", "没配双机检查" in st[0]["result"] or "没配" in st[0]["result"],
          st[0]["result"] if st else None)
    check("产出里写明未执行 + 原因",
          "【双机比对" in res["output"] and "未执行" in res["output"], res["output"][-200:])
    check("其余阶段不受影响（SURVEY/PLAN/GATE/ACT/VERIFY/REPORT 仍在）",
          all(any(s["title"].startswith(k) for s in res["steps"])
              for k in ("SURVEY", "PLAN", "GATE", "ACT", "VERIFY", "REPORT")),
          [s["title"] for s in res["steps"]])


if __name__ == "__main__":
    t1_normalize()
    t2_local()
    t3_remote_runner()
    t4_compare()
    t5_multi()
    t6_integration()
    t7_not_configured()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("port 双机验证测试全部通过")
    sys.exit(0)